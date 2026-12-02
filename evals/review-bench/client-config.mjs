// Adds the on-site model server to OpenCode's config, as provider "client".
// Done in the container at run time, so no address or model name is baked into the image.
import { readFileSync, writeFileSync } from "node:fs";

const [path] = process.argv.slice(2);
const { MODEL_URL, RB_CONFIG_MODEL = "", MODEL_CONTEXT = "65536", MODEL_OUTPUT = "8192" } = process.env;
if (!RB_CONFIG_MODEL.startsWith("client/")) {
  console.error(`with MODEL_URL set, --model must be client/<model id on your server>, got '${RB_CONFIG_MODEL}'`);
  process.exit(2);
}
const config = JSON.parse(readFileSync(path, "utf8"));
config.provider = {
  client: {
    npm: "@ai-sdk/openai-compatible",
    name: "On-site model server",
    // The key stays in the environment: OpenCode substitutes it when it reads the file.
    options: { baseURL: MODEL_URL, apiKey: "{env:MODEL_API_KEY}" },
    models: {
      [RB_CONFIG_MODEL.slice("client/".length)]: {
        limit: { context: Number(MODEL_CONTEXT), output: Number(MODEL_OUTPUT) },
      },
    },
  },
};
writeFileSync(path, JSON.stringify(config, null, 2));
