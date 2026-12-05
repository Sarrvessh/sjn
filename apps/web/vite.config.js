import {defineConfig} from "vite";
const api = process.env.SJN_DEV_API_URL || "http://127.0.0.1:8010";
export default defineConfig({server:{proxy:{"/v1":api,"/health":api}}});
