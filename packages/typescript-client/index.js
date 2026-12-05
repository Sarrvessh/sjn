/** Server-side client. Keep workspace keys outside browser bundles. */
export class SJN {
  #key;
  constructor(baseURL, apiKey) {
    const url = new URL(baseURL);
    const local = ["127.0.0.1","localhost","[::1]"].includes(url.hostname);
    if ((url.protocol !== "https:" && !(local && url.protocol === "http:")) ||
        url.username || url.password || url.search || url.hash) throw new Error("Invalid API base URL");
    this.baseURL = url.href.replace(/\/$/, "");
    this.#key = apiKey;
  }
  async invoke(deploymentId, input, options = {}) {
    if (!/^[a-f\d]{8}-(?:[a-f\d]{4}-){3}[a-f\d]{12}$/i.test(deploymentId)) throw new Error("Invalid deployment ID");
    const headers = {"Authorization":"Bearer "+this.#key,"Content-Type":"application/json"};
    if (options.idempotencyKey) headers["Idempotency-Key"] = options.idempotencyKey;
    const response = await fetch(this.baseURL + "/v1/deployments/" + deploymentId + "/invoke", {
      method:"POST", redirect:"error", headers, signal:options.signal ?? AbortSignal.timeout(65000),
      body:JSON.stringify({input,max_output_tokens:options.maxOutputTokens ?? 512})
    });
    const data = await response.json();
    if (!response.ok) throw new SJNError(response.status, data);
    return data;
  }
}
export class SJNError extends Error {
  constructor(status, details) {
    super("SJN request failed with HTTP "+status);
    this.status=status;
    this.details=details;
  }
}
