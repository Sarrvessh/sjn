import test from "node:test";
import assert from "node:assert/strict";
import {SJN,SJNError} from "./index.js";

test("sends a bounded invocation and preserves structured errors",async t=>{
  const client=new SJN("http://localhost:8010","synthetic");
  t.mock.method(globalThis,"fetch",async (url,opts)=>{
    assert.equal(opts.headers.Authorization,"Bearer synthetic");
    assert.equal(opts.headers["Idempotency-Key"],"invoice");
    assert.equal(opts.redirect,"error");
    assert.match(url,/\/invoke$/);
    assert.deepEqual(JSON.parse(opts.body),{input:"hello",max_output_tokens:128});
    return Response.json({status:"validation_failed"},{status:422});
  });
  await assert.rejects(client.invoke("12345678-1234-1234-1234-123456789012","hello",
    {maxOutputTokens:128,idempotencyKey:"invoice"}),e=>e instanceof SJNError && e.status===422);
});
test("requires a secure remote endpoint",()=>assert.throws(()=>new SJN("http://example.com","key")));
