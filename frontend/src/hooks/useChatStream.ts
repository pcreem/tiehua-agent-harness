import { useCallback, useRef, useState } from "react";
import { ChatMessage } from "@/types";

export type SSEEventType =
  | "run_started"
  | "run_completed"
  | "status"
  | "tool_start"
  | "tool_end"
  | "evaluation"
  | "node_started"
  | "node_completed"
  | "retry_decision"
  | "final"
  | "error";

export interface SSEEvent {
  event: SSEEventType;
  data: any;
}

export interface UseChatStreamOptions {
  onMessage?: (message: ChatMessage) => void;
  onStatus?: (stage: string) => void;
  onToolStart?: (toolName: string, args?: any) => void;
  onToolEnd?: (toolName: string, result: any) => void;
  onEvaluation?: (data: { status: string; score?: number; items?: Array<{ name?: string; criterion?: string; passed?: boolean; score?: number; reason?: string; message?: string }>; criteria_results?: Array<{ name?: string; criterion?: string; passed?: boolean; score?: number; reason?: string; message?: string }> }) => void;
  onNodeStart?: (node: string, attempt?: number) => void;
  onNodeComplete?: (node: string, attempt?: number, data?: any) => void;
  onRetryDecision?: (decision: string, attempt?: number, node?: string, data?: any) => void;
  onFinal?: (answer: string, conversationId: string, structuredData?: any, status?: string) => void;
  onError?: (error: string) => void;
  onSafetyBlock?: (violations: any[]) => void;
}

export function useChatStream(options: UseChatStreamOptions = {}) {
  const abortRef = useRef<AbortController | null>(null);
  const [isStreaming, setIsStreaming] = useState(false);
  const [error, setError] = useState<string | null>(null);

    const parseSSEStream = async (
      reader: ReadableStreamDefaultReader<Uint8Array>,
      onEvent: (event: SSEEvent) => void
    ) => {
      const decoder = new TextDecoder();
      let buffer = "";
      let currentEvent: SSEEventType | null = null;
      let currentData = "";

      const flushEvent = () => {
        if (!currentEvent) return;
        try {
          const data = currentData ? JSON.parse(currentData) : {};
          onEvent({ event: currentEvent, data });
        } catch {
          // 忽略解析錯誤，但仍標記事件已處理
        }
        currentEvent = null;
        currentData = "";
      };

      while (true) {
        const { value, done } = await reader.read();
        if (done) {
          // 流結束時，處理剩餘的緩衝數據
          if (buffer.trim()) {
            buffer += "\n";
            const lines = buffer.split("\n");
            buffer = "";
            for (const line of lines) {
              if (line.startsWith("event:")) {
                currentEvent = line.slice(6).trim() as SSEEventType;
              } else if (line.startsWith("data:")) {
                currentData += line.slice(5).trim();
              } else if (line === "" && currentEvent) {
                flushEvent();
              }
            }
          }
          // 處理最後一個未閉合的事件
          if (currentEvent) {
            flushEvent();
          }
          break;
        }

        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n");
        buffer = lines.pop() || "";

        for (const line of lines) {
          if (line.startsWith("event:")) {
            currentEvent = line.slice(6).trim() as SSEEventType;
          } else if (line.startsWith("data:")) {
            currentData += line.slice(5).trim();
          } else if (line === "" && currentEvent) {
            flushEvent();
          }
        }
      }
    };

  const send = useCallback(
    async (
      message: string,
      conversationId: string | undefined,
      appendMessage: (msg: ChatMessage) => void,
      role = "local_guide",
      language = "zh-TW",
      outputFormat = "markdown_output"
    ) => {
      if (abortRef.current) {
        abortRef.current.abort();
      }

      const controller = new AbortController();
      abortRef.current = controller;

      setIsStreaming(true);
      setError(null);

      const userMsg: ChatMessage = {
        id: `msg_${Date.now()}`,
        role: "user",
        content: message,
        createdAt: new Date().toISOString(),
        status: "completed",
      };
      appendMessage(userMsg);

      let assistantMsg: ChatMessage = {
        id: `msg_${Date.now() + 1}`,
        role: "assistant",
        content: "",
        createdAt: new Date().toISOString(),
        status: "streaming",
      };
      appendMessage(assistantMsg);

      const assistantMsgId = assistantMsg.id;

      try {
        const res = await fetch("/api/v1/chat/stream", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            message,
            conversation_id: conversationId,
            language,
            role,
            output_format: outputFormat,
          }),
          signal: controller.signal,
        });

        if (!res.ok || !res.body) {
          throw new Error(`HTTP ${res.status}`);
        }

        const reader = res.body.getReader();

        await parseSSEStream(reader, (event) => {
          switch (event.event) {
            case "run_started":
            case "status":
              options.onStatus?.(event.data.stage || "running");
              break;
            case "tool_start":
              options.onToolStart?.(event.data.name, event.data.arguments);
              break;
            case "tool_end":
              options.onToolEnd?.(event.data.name, event.data.result);
              break;
            case "evaluation":
              options.onEvaluation?.(event.data);
              break;
            case "node_started":
              options.onNodeStart?.(event.data.node, event.data.attempt);
              break;
            case "node_completed":
              options.onNodeComplete?.(event.data.node, event.data.attempt, event.data);
              break;
            case "retry_decision":
              options.onRetryDecision?.(event.data.decision, event.data.attempt, event.data.node, event.data);
              break;
            case "run_completed":
              break;
            case "final": {
              const answer = event.data.answer || "";
              const convId = event.data.conversation_id || conversationId || "";
              const structuredData = event.data.structured_data || {};

              // Safety block: if blocked, show violations and use refusal answer
              const safetyViolations = structuredData.safety_violations || [];
              if (safetyViolations.length > 0) {
                options.onSafetyBlock?.(safetyViolations);
              }

              appendMessage({
                id: assistantMsgId,
                role: "assistant",
                content: answer,
                createdAt: new Date().toISOString(),
                status: "completed",
                structuredData,
                tool_results: event.data.tool_results || [],
              });
              options.onFinal?.(answer, convId, structuredData, event.data.status);
              break;
            }
            case "error":
              setError(event.data.message || "發生錯誤");
              options.onError?.(event.data.message || "發生錯誤");
              // 將串流中的助理訊息標記為失敗，避免永遠停在「回應中…」
              appendMessage({
                id: assistantMsgId,
                role: "assistant",
                content: "",
                createdAt: new Date().toISOString(),
                status: "failed",
                structuredData: { error: event.data.message || "發生錯誤" },
              });
              break;
          }
        });
      } catch (err: any) {
        if (err.name === "AbortError") {
          setIsStreaming(false);
          return;
        }
        setError(err.message || "串流連線失敗");
        options.onError?.(err.message || "串流連線失敗");
        // 將串流中的助理訊息標記為失敗
        appendMessage({
          id: assistantMsgId,
          role: "assistant",
          content: "",
          createdAt: new Date().toISOString(),
          status: "failed",
          structuredData: { error: err.message || "串流連線失敗" },
        });
      } finally {
        if (!abortRef.current || abortRef.current === controller) {
          setIsStreaming(false);
          abortRef.current = null;
        }
      }
    },
    [options]
  );

  const abort = useCallback(() => {
    if (abortRef.current) {
      abortRef.current.abort();
      abortRef.current = null;
    }
    setIsStreaming(false);
  }, []);

  return { send, abort, isStreaming, error };
}
