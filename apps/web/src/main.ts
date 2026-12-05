import { createClient } from "@supabase/supabase-js";
import "./styles.css";

function el<T extends HTMLElement>(id:string) { return document.getElementById(id) as T; }
const notify=(message:string)=>{el("notice").textContent=message;};
const show=(id:string,on:boolean)=>{el(id).hidden=!on;};
const spaces=el<HTMLSelectElement>("spaces");
let current="", section="Overview", epoch=0;
let supabase:ReturnType<typeof createClient>;
const sections=["Overview","Providers","Schemas","Deployments","API keys","Evaluations"];
function field(form:HTMLFormElement,name:string){return String(new FormData(form).get(name) ?? "");}
function text(tag:string,value:string){const node=document.createElement(tag);node.textContent=value;return node;}
async function api(path:string,method="GET",body?:unknown) {
  const {data:{session}}=await supabase.auth.getSession();
  if(!session) throw Error("Sign in to continue.");
  const response=await fetch("/v1/"+path,{method,headers:{"Authorization":"Bearer "+session.access_token,
    "X-Workspace-ID":current || "00000000-0000-0000-0000-000000000000","Content-Type":"application/json"},
    body:body===undefined?undefined:JSON.stringify(body)});
  if(response.status===204)return null;
  const data=await response.json();
  if(!response.ok)throw Error(data.error?.message ?? data.error?.code ?? data.status ?? "Request failed ("+response.status+")");
  return data;
}
function handle(work:()=>Promise<void>){return async(event:Event)=>{
  event.preventDefault(); const node=event.currentTarget as HTMLElement;
  const button=node instanceof HTMLFormElement ? (event as SubmitEvent).submitter : node;
  if(button instanceof HTMLButtonElement)button.disabled=true;
  notify("");try{await work();}catch(e){notify(e instanceof Error?e.message:String(e));}
  finally{if(button instanceof HTMLButtonElement)button.disabled=false;}
};}
function formBlock(parent:HTMLElement,title:string,markup:string,action:(form:HTMLFormElement)=>Promise<void>){
  const form=document.createElement("form");form.innerHTML=markup;form.prepend(text("h2",title));
  form.onsubmit=handle(()=>action(form));parent.append(form);return form;
}
function table(parent:HTMLElement,headers:string[],rows:unknown[][],empty:string){
  const box=document.createElement("article");parent.append(box);
  if(!rows.length){box.append(text("p",empty));return;}
  const tbl=document.createElement("table");const head=tbl.createTHead().insertRow();
  headers.forEach(h=>head.append(text("th",h)));const body=tbl.createTBody();
  rows.forEach(row=>{const tr=body.insertRow();row.forEach(value=>{tr.insertCell().textContent=String(value??"—");});});
  box.append(tbl);
}
function options(form:HTMLFormElement,name:string,items:{id:string,name:string}[]){
  const select=form.elements.namedItem(name) as HTMLSelectElement;
  items.forEach(row=>select.add(new Option(row.name,row.id)));
}
async function refresh(){
  const generation=++epoch, root=document.createElement("div");
  const active=section;
  const result=(value:unknown)=>root.append(text("pre",JSON.stringify(value,null,2)));
  const name='<label>Name<input name="name" maxlength="100" required></label>';
  const go=(label:string)=>'<button class="primary">'+label+'</button>';
  const select=(label:string,id:string)=>'<label>'+label+'<select required name="'+id+'"></select></label>';
  const tabs=document.querySelector("nav")!;tabs.replaceChildren();
  for(const item of sections){
    const b=text("button",item);if(item===section)b.setAttribute("aria-current","page");
    b.onclick=handle(async()=>{section=item;await refresh();});tabs.append(b);
  }
  el("view").replaceChildren(text("p","Loading…"));
  if(active==="Overview"){
    const usage=await api("usage"),requests=await api("requests");
    root.append(text("h2","Request activity"));
    table(root,["Status","Requests","Mean latency (ms)"],usage.map((r:Record<string,unknown>)=>[r.status,r.requests,r.mean_ms]),"Invoke a deployment to see measured usage here.");
    table(root,["Request","Status","Revision","Latency (ms)"],requests.map((r:Record<string,unknown>)=>[r.id,r.status,r.revision,r.elapsed_ms]),"No requests in this workspace.");
  }else if(active==="Providers"){
    const rows=await api("providers");table(root,["Provider","OpenRouter model"],rows.map((r:Record<string,unknown>)=>[r.name,r.model]),"Connect OpenRouter to enable hosted generation.");
    formBlock(root,"Connect OpenRouter",name+'<label>Model ID<input name="model" required placeholder="organization/model"></label><label>Provider API key<input type="password" name="api_key" autocomplete="off" required></label>'+go("Save provider"),async f=>{
      await api("providers","POST",{name:field(f,"name"),model:field(f,"model"),api_key:field(f,"api_key")});f.reset();await refresh();});
  }else if(active==="Schemas"){
    const rows=await api("schemas");
    table(root,["Schema","Format","ID"],rows.map((r:Record<string,unknown>)=>[r.name,r.format,r.id]),"Create a contract to publish your first version.");
    const f=formBlock(root,"Schema editor",select("Draft","draft")+name+'<label>Format<select name="format"><option>json_schema</option><option>ebnf</option></select></label><label>Definition<textarea name="definition" spellcheck="false" required></textarea></label>'+go("Save draft"),async form=>{
      const fmt=field(form,"format"),raw=field(form,"definition"),id=field(form,"draft");
      await api(id?"schemas/"+id:"schemas",id?"PATCH":"POST",{name:field(form,"name"),format:fmt,definition:fmt==="ebnf"?raw:JSON.parse(raw)});await refresh();});
    const draft=f.elements.namedItem("draft") as HTMLSelectElement;draft.required=false;draft.add(new Option("New draft",""));options(f,"draft",rows);
    const editor=f.elements.namedItem("definition") as HTMLTextAreaElement;
    editor.value=JSON.stringify({type:"object",properties:{answer:{enum:["yes","no"]}},required:["answer"],additionalProperties:false},null,2);
    draft.onchange=handle(async()=>{if(!draft.value){f.reset();return;}const row=await api("schemas/"+draft.value);
      (f.elements.namedItem("name") as HTMLInputElement).value=row.name;(f.elements.namedItem("format") as HTMLSelectElement).value=row.format;
      editor.value=row.format==="ebnf"?row.definition:JSON.stringify(JSON.parse(row.definition),null,2);});
    if(rows.length){const publish=formBlock(root,"Publish a version",select("Saved draft","schema")+go("Compile and publish"),async form=>result(await api("schemas/"+field(form,"schema")+"/publish","POST")));options(publish,"schema",rows);}
  }else if(active==="Deployments"){
    const [deps,schemas,providers]=await Promise.all([api("deployments"),api("schemas"),api("providers")]);
    const releases=(await Promise.all(schemas.map(async(s:{id:string,name:string})=>(await api("schemas/"+s.id+"/versions")).map((v:{id:string,version:number})=>({id:v.id,name:s.name+" · v"+v.version}))))).flat();
    const f=formBlock(root,"Pin a deployment",name+select("Published schema","version")+select("Provider","provider")+go("Create deployment"),async form=>{
      await api("deployments","POST",{name:field(form,"name"),schema_version_id:field(form,"version"),provider_id:field(form,"provider")});await refresh();});
    options(f,"version",releases);options(f,"provider",providers);
    if(deps.length){const run=formBlock(root,"Invoke deployment",select("Deployment","deployment")+'<label>Input<textarea name="input" required></textarea></label>'+go("Generate"),async form=>result(await api("deployments/"+field(form,"deployment")+"/invoke","POST",{input:field(form,"input")})));options(run,"deployment",deps);}
  }else if(active==="API keys"){
    const rows=await api("api-keys");table(root,["Name","Prefix","Expires","Revoked"],rows.map((r:Record<string,unknown>)=>[r.name,r.prefix,r.expires_at,r.revoked_at]),"Programmatic keys belong to this workspace.");
    formBlock(root,"Issue an invocation key",name+'<label>Expires on<input type="date" name="expires" required></label>'+go("Create key"),async form=>{
      const created=await api("api-keys","POST",{name:field(form,"name"),scopes:["generation:write"],expires_at:new Date(field(form,"expires")+"T23:59:59Z").toISOString()});
      await refresh();el("view").prepend(text("pre",created.key),text("p","Copy this key now. It is shown once."));});
    const activeKeys=rows.filter((r:{revoked_at:string|null})=>!r.revoked_at);if(activeKeys.length){const form=formBlock(root,"Revoke access",select("Key","id")+go("Revoke key"),async f=>{await api("api-keys/"+field(f,"id"),"DELETE");await refresh();});options(form,"id",activeKeys);}
  }else{
    const [datasets,deps,runs]=await Promise.all([api("datasets"),api("deployments"),api("evaluations")]);
    table(root,["Run","Status","Examples","Exact matches"],runs.map((r:Record<string,unknown>)=>[r.id,r.status,r.total,r.exact_matches]),"Run a dataset against a pinned deployment to compare outputs.");
    formBlock(root,"Create dataset",name+'<label>Examples (JSON array)<textarea required name="items" placeholder=\'[{"input":"Return yes","expected":{"answer":"yes"}}]\'></textarea></label>'+go("Save dataset"),async f=>{await api("datasets","POST",{name:field(f,"name"),items:JSON.parse(field(f,"items"))});await refresh();});
    if(datasets.length&&deps.length){const f=formBlock(root,"Evaluate a deployment",select("Dataset","dataset")+select("Deployment","deployment")+go("Queue evaluation"),async form=>{await api("evaluations","POST",{dataset_id:field(form,"dataset"),deployment_id:field(form,"deployment")});await refresh();});options(f,"dataset",datasets);options(f,"deployment",deps);}
  }
  if(epoch===generation)el("view").replaceChildren(root);
}
async function listSpaces(){
  await api("me");const rows=await api("workspaces");spaces.replaceChildren();
  rows.forEach((r:{id:string,name:string})=>spaces.add(new Option(r.name,r.id)));
  if(rows.some((r:{id:string})=>r.id===current))spaces.value=current;
  current=spaces.value;show("workspace-label",!!current);show("create-space",!current);show("resources",!!current);
  el("space-title").textContent=spaces.selectedOptions[0]?.textContent??"Create your first workspace";
  if(current)await refresh();
}
async function start(){
  const url=import.meta.env.VITE_SUPABASE_URL,key=import.meta.env.VITE_SUPABASE_PUBLISHABLE_KEY;
  if(!url||!key){el<HTMLFormElement>("auth").querySelectorAll("button").forEach(b=>b.disabled=true);notify("Account access requires the operator to configure Supabase Auth.");return;}
  supabase=createClient(url,key,{auth:{flowType:"pkce"}});
  supabase.auth.onAuthStateChange((event,session)=>{
    if(event==="PASSWORD_RECOVERY"){show("entry",false);show("console",false);show("recovery",true);return;}
    if(event==="TOKEN_REFRESHED"||event==="USER_UPDATED")return;
    show("entry",!session);show("console",!!session);show("logout",!!session);show("recovery",false);
    if(session){setTimeout(()=>listSpaces().catch(e=>notify(e.message)),0);}
    else{current="";++epoch;el("view").replaceChildren();show("workspace-label",false);}
  });
  el<HTMLFormElement>("auth").onsubmit=async ev=>{
    ev.preventDefault();const form=ev.currentTarget as HTMLFormElement, mode=(ev.submitter as HTMLButtonElement)?.value;
    const email=field(form,"email"), password=field(form,"password");
    const redirectTo=location.origin+"/";
    try{const reply=mode==="reset"?await supabase.auth.resetPasswordForEmail(email,{redirectTo}):
      mode==="register"?await supabase.auth.signUp({email,password,options:{emailRedirectTo:redirectTo}}):await supabase.auth.signInWithPassword({email,password});
      if(reply.error)throw reply.error;form.reset();notify(mode==="reset"||mode==="register"?"Check your email to continue.":"");
    }catch(e){notify(e instanceof Error?e.message:String(e));}
  };
  el<HTMLFormElement>("recovery").onsubmit=handle(async()=>{const {error}=await supabase.auth.updateUser({password:field(el("recovery"),"password")});if(error)throw error;await supabase.auth.signOut();notify("Password updated. Sign in again.");});
  el("logout").onclick=handle(async()=>{const {error}=await supabase.auth.signOut();if(error)throw error;});
  el("add-workspace").onclick=()=>show("create-space",true);
  el<HTMLFormElement>("create-space").onsubmit=handle(async()=>{const form=el<HTMLFormElement>("create-space");const row=await api("workspaces","POST",{name:field(form,"name")});current=row.id;form.reset();await listSpaces();});
  spaces.onchange=handle(async()=>{current=spaces.value;section="Overview";await listSpaces();});
}
void start().catch(e=>notify(e.message));
