import assert from "node:assert/strict";
import fs from "node:fs";
import ts from "typescript";

const source = fs.readFileSync(new URL("../src/modules/chat/chatStream.ts", import.meta.url), "utf8");
const compiled = ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext } }).outputText;
const { readChatStream } = await import(`data:text/javascript;base64,${Buffer.from(compiled).toString("base64")}`);
const encoder = new TextEncoder();
const stream = (text, byteChunks = false) => new ReadableStream({
  start(controller) {
    const bytes = encoder.encode(text);
    if (byteChunks) for (const byte of bytes) controller.enqueue(Uint8Array.of(byte));
    else controller.enqueue(bytes);
    controller.close();
  },
});

const rows = [];
await readChatStream(stream('data: {"delta":"Áo chạy bộ"}\r\n\r\ndata: {"done":true,"reply":"Giá đã kiểm tra"}\r\n\r\n', true), (event) => rows.push(event));
assert.deepEqual(rows, [{ delta: "Áo chạy bộ" }, { done: true, reply: "Giá đã kiểm tra" }]);
const last = [];
await readChatStream(stream('data: {"done":true,"reply":"Xong"}'), (event) => last.push(event));
assert.equal(last[0].reply, "Xong");
await assert.rejects(() => readChatStream(stream('data: {"delta":"Bản nháp"}\n\n'), () => {}), /Incomplete/);
await assert.rejects(() => readChatStream(stream('data: invalid json\n\n'), () => {}));
await assert.rejects(() => readChatStream(stream('data: {"error":"upstream failed"}\n\n'), () => {}), /failed/);
await assert.rejects(() => readChatStream(stream('data: {"done":true}\n\n'), () => {}), /Missing/);
console.log(JSON.stringify({ checks: 6, passed: 6, scope: "offline SSE protocol; not live chatbot validation" }));
