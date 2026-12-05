const get = id => document.getElementById(id);
const object = properties => ({type: 'object', properties, required: Object.keys(properties), additionalProperties: false});
const examples = {
  simple: {prompt: 'Should the service remain available? Return answer yes.', schema: object({answer: {type: 'string', enum: ['yes', 'no']}})},
  incident: {prompt: 'Fictional incident: checkout failed for 47 minutes, affecting 183 orders. Gateway timeouts caused the outage. Switching to the backup gateway resolved it. Severity high. Extract the incident and propose exactly two follow-up actions.', schema: object({incident: object({severity: {type: 'string', enum: ['low','medium','high','critical']}, duration_minutes: {type: 'integer'}, affected_orders: {type: 'integer'}, root_cause: {type: 'string'}, mitigation: {type: 'string'}}), actions: {type: 'array', minItems: 2, maxItems: 2, items: object({task: {type: 'string'}, priority: {type: 'string', enum: ['low','medium','high']}})}})}
};
let active;
function load() { const ex = examples[get('example').value]; get('prompt').value = ex.prompt; get('schema').value = JSON.stringify(ex.schema, null, 2); }
load();
get('example').addEventListener('change', load);
get('stop').addEventListener('click', () => active?.abort());
get('copy').addEventListener('click', async () => {try {await navigator.clipboard.writeText(get('output').textContent); get('feedback').textContent = 'JSON copied.';} catch {get('feedback').textContent = 'Select the result and copy it with your keyboard.';}});
get('controls').addEventListener('submit', async event => {
  event.preventDefault(); if (active) return;
  get('feedback').textContent = '';
  try {
    const schema = JSON.parse(get('schema').value);
    if (!schema || schema.type !== 'object') throw new Error('Use an object schema with type, properties, required, and additionalProperties.');
    active = new AbortController(); get('hosted').disabled = true; get('stop').disabled = false; get('copy').disabled = true;
    get('outcome').textContent = 'Generating…'; get('validation').textContent = 'Waiting for Tinsel Alpha. This may take up to a minute.';
    const response = await fetch('/playground/openrouter', {method: 'POST', headers: {'Content-Type':'application/json'}, signal: active.signal, body: JSON.stringify({prompt: get('prompt').value, json_schema: schema, max_new_tokens: Number(get('limit').value)})});
    const result = await response.json();
    if (!response.ok) throw new Error(result.error?.message || `Request failed (${response.status}).`);
    get('output').textContent = JSON.stringify(JSON.parse(result.text), null, 2);
    const valid = result.validation.grammar_valid && result.validation.schema_valid;
    get('outcome').textContent = valid ? 'Complete' : 'Validation failed';
    get('validation').textContent = valid ? 'Schema valid · All structure checks passed' : 'The model output did not pass validation. Review the schema or try again.';
    get('copy').disabled = false;
  } catch (error) {get('outcome').textContent = error.name === 'AbortError' ? 'Stopped' : 'Error'; get('feedback').textContent = error.message; get('validation').textContent = 'No verified result for this request.';}
  finally {active = null; get('hosted').disabled = false; get('stop').disabled = true;}
});
try {const response = await fetch('/playground/'); get('connection').textContent = response.ok ? 'Service connected' : 'Service unavailable';} catch {get('connection').textContent = 'Service unavailable';}
