import { useRef, useState } from 'react'
import { Alert, Button, Card, Input, Space, Tag, Typography } from 'antd'
import { authHeaders, parseSseFrame } from '../api/client'
import type { SourceRef } from '../api/types'

interface ChatMessage {
  role: 'user' | 'assistant'
  content: string
  sources?: SourceRef[]
  citationValid?: boolean
  retrievalMs?: number
  llmMs?: number
  degraded?: boolean
  error?: string
}

const WELCOME: ChatMessage = {
  role: 'assistant',
  content: '你好，我是票务规则助手。可以问我退票手续费、改签、儿童票、座位释放、发票等问题。',
}

export function AskPage() {
  const [question, setQuestion] = useState('')
  const [messages, setMessages] = useState<ChatMessage[]>([WELCOME])
  const [sending, setSending] = useState(false)
  const listRef = useRef<HTMLDivElement>(null)

  const patchAssistant = (patch: Partial<ChatMessage>) => {
    setMessages((current) => {
      const copy = [...current]
      const index = copy.length - 1
      if (index >= 0 && copy[index].role === 'assistant') {
        copy[index] = { ...copy[index], ...patch }
      }
      return copy
    })
  }

  const appendAssistantText = (text: string) => {
    setMessages((current) => {
      const copy = [...current]
      const index = copy.length - 1
      if (index >= 0 && copy[index].role === 'assistant') {
        copy[index] = { ...copy[index], content: copy[index].content + text }
      }
      return copy
    })
  }

  const send = async () => {
    const q = question.trim()
    if (!q || sending) return
    setQuestion('')
    setSending(true)
    setMessages((current) => [...current, { role: 'user', content: q }, { role: 'assistant', content: '' }])

    try {
      const response = await fetch('/api/v1/ask/stream', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeaders() },
        body: JSON.stringify({ question: q }),
      })
      if (!response.ok || !response.body) {
        throw new Error(`HTTP ${response.status}`)
      }
      const reader = response.body.getReader()
      const decoder = new TextDecoder()
      let buffer = ''
      let finished = false

      while (!finished) {
        const { done, value } = await reader.read()
        if (done) break
        buffer += decoder.decode(value, { stream: true })
        const frames = buffer.split('\n\n')
        buffer = frames.pop() ?? ''
        for (const frame of frames) {
          const parsed = parseSseFrame(frame)
          if (!parsed) continue
          const { event, data } = parsed
          if (event === 'retrieval') {
            patchAssistant({
              sources: (data.sources as SourceRef[]) ?? [],
              retrievalMs: Number(data.retrieval_ms ?? 0),
            })
          } else if (event === 'delta') {
            appendAssistantText(String(data.text ?? ''))
          } else if (event === 'done') {
            patchAssistant({
              citationValid: Boolean(data.citation_valid),
              retrievalMs: Number(data.retrieval_ms ?? 0),
              llmMs: Number(data.llm_ms ?? 0),
              degraded: Boolean(data.degraded),
            })
            finished = true
          } else if (event === 'error') {
            patchAssistant({
              content: String(data.answer ?? data.message ?? '查询失败'),
              error: String(data.message ?? data.code ?? 'error'),
              degraded: true,
            })
            finished = true
          }
        }
        listRef.current?.scrollTo({ top: listRef.current.scrollHeight })
      }
      if (finished) {
        await reader.cancel().catch(() => undefined)
      }
    } catch (error) {
      patchAssistant({
        content: '请求失败，请确认项目1 服务正在运行。',
        error: error instanceof Error ? error.message : String(error),
      })
    } finally {
      setSending(false)
      listRef.current?.scrollTo({ top: listRef.current.scrollHeight })
    }
  }

  return (
    <div className="page">
      <Card title="规则问答（RAG · SSE 流式）" extra={<Button onClick={() => setMessages([WELCOME])}>新对话</Button>}>
        <div className="chat-box" ref={listRef}>
          {messages.map((message, index) => (
            <div key={index} className={`chat-item ${message.role === 'user' ? 'chat-user' : 'chat-assistant'}`}>
              <div style={{ whiteSpace: 'pre-wrap' }}>{message.content || (sending && index === messages.length - 1 ? '思考中…' : '')}</div>
              {message.error && <Alert style={{ marginTop: 8 }} type="warning" showIcon message={message.error} />}
              {message.sources && message.sources.length > 0 && (
                <Space wrap style={{ marginTop: 8 }}>
                  {message.sources.map((source) => (
                    <Tag key={source.doc_id}>{source.doc_id} · {source.title}</Tag>
                  ))}
                </Space>
              )}
              {message.role === 'assistant' && message.citationValid !== undefined && (
                <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                  citationValid={String(message.citationValid)} · 检索 {message.retrievalMs ?? 0}ms · LLM {message.llmMs ?? 0}ms
                </Typography.Text>
              )}
            </div>
          ))}
        </div>
        <Space.Compact style={{ width: '100%' }}>
          <Input.TextArea
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            placeholder="例如：开场前 5 小时退票扣多少手续费？"
            autoSize={{ minRows: 2, maxRows: 5 }}
            onPressEnter={(event) => {
              if (!event.shiftKey) {
                event.preventDefault()
                void send()
              }
            }}
          />
          <Button type="primary" onClick={() => void send()} loading={sending} style={{ height: 'auto' }}>
            发送
          </Button>
        </Space.Compact>
      </Card>
    </div>
  )
}