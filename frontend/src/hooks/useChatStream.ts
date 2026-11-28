import { useCallback, useRef, useState } from "react";
import { ChatMessage } from "@/types";

export type SSEEventType =
  | "run_started"
  | "run_completed"
  | "status"
  | "tool_start"
  | "tool_end"
  | "evaluation"
  | "final"
  | "error";

export interface SSEEvent {
  event: SSEEventType;
  data: any;
}

export interface UseChatStreamOptions {
  onMessage?: (message: ChatMessage) => void;
  onStatus?: (stage: string) => void;
  onToolStart?: (toolName: string) => void;
  onToolEnd?: (toolName: string, result: any) => void;
  onEvaluation?: (status: string) => void;
  onFinal?: (answer: string, conversationId: string) => void;
  onError?: (error: string) => void;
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

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split("\n");
      buffer = lines.pop() || "";

      for (const line of lines) {
        if (line.startsWith("event:")) {
          currentEvent = line.slice(6).trim() as SSEEventType;
        } else if (line.startsWith("data:")) {
          currentData += line.slice(5).trim();
        } else if (line === "" && currentEvent) {
          try {
            const data = currentData ? JSON.parse(currentData) : {};
            onEvent({ event: currentEvent, data });
          } catch {
            // ignore parse errors
          }
          currentEvent = null;
          currentData = "";
        }
      }
    }
  };

  const send = useCallback(
    async (
      message: string,
      conversationId: string | undefined,
      appendMessage: (msg: ChatMessage) => void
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
            language: "zh-TW",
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
              options.onToolStart?.(event.data.name);
              appendMessage({
                id: `tool_${Date.now()}`,
                role: "assistant",
                content: "",
                createdAt: new Date().toISOString(),
                status: "streaming",
                structuredData: {
                  toolCalls: [{ name: event.data.name, arguments: event.data.arguments || {} }],
                },
              });
              break;
            case "tool_end":
              options.onToolEnd?.(event.data.name, event.data.result);
              break;
            case "evaluation":
              options.onEvaluation?.(event.data.status);
              break;
            case "run_completed":
              break;
            case "final": {
              const answer = event.data.answer || "";
              const convId = event.data.conversation_id || conversationId || "";
              appendMessage({
                id: assistantMsgId,
                role: "assistant",
                content: answer,
                createdAt: new Date().toISOString(),
                status: "completed",
                structuredData: event.data.structured_data || {},
              });
              options.onFinal?.(answer, convId);
              break;
            }
            case "error":
              setError(event.data.message || "發生錯誤");
              options.onError?.(event.data.message || "發生錯誤");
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
