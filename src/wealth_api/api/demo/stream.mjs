// FastAPI sends one JSON data line per event. Network chunks can split
// a UTF-8 character or a frame, or carry multiple events and keepalives.
export async function readSummary(body, append) {
  const reader = body.pipeThrough(new TextDecoderStream("utf-8", {fatal: true})).getReader();
  let buffer = "";
  let hasText = false;
  try {
    while (true) {
      const {value, done} = await reader.read();
      if (done) throw new Error("Stream ended before completion");
      const frames = (buffer + value).split(/\r?\n\r?\n/);
      buffer = frames.pop();
      for (const frame of frames) {
        const lines = frame.split(/\r?\n/);
        const event = lines.find(line => line.startsWith("event:"))?.slice(6).trim();
        if (!event) continue;
        if (event === "error") throw new Error("Summary failed");
        if (event === "done" && hasText) return;
        const data = lines.find(line => line.startsWith("data:"));
        const text = data && JSON.parse(data.slice(5)).text;
        if (event !== "delta" || typeof text !== "string") throw new Error("Invalid event");
        hasText ||= Boolean(text.trim());
        append(text);
      }
    }
  } finally {
    await reader.cancel().catch(() => {});
  }
}
