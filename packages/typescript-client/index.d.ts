export interface Generation<T = unknown> {
  id: string;
  status: "completed";
  deployment_revision: number;
  schema_version_id: string;
  data: T;
  inference: {provider: string; model: string; enforcement_mode: string; native_token_masking: boolean};
  validation: {complete:boolean; syntax_valid:boolean|null; schema_valid:boolean|null; grammar_valid:boolean};
  timing: {total_ms:number};
  usage: {input_tokens:number|null;output_tokens:number|null;estimated_cost:number|null};
}
export class SJN {
  constructor(baseURL:string,apiKey:string);
  invoke<T=unknown>(deploymentId:string,input:string,options?:{
    maxOutputTokens?:number;idempotencyKey?:string;signal?:AbortSignal
  }):Promise<Generation<T>>;
}
export class SJNError extends Error {readonly status:number;readonly details:unknown;}
