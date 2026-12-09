# Groq

Sellbird can use Groq's hosted text models. Create a Groq account and API key in the Groq console, then add the key to your existing `.env` file:

```dotenv
GROQ_API_KEY=your_groq_api_key_here
```

Keep the key private. Do not paste it into a terminal command or share it in chat. In `sellbird.yaml`, select:

```yaml
brain:
  provider: groq
  model: qwen/qwen3.8-27b
  groq_daily_calls: 30
```

Supported text models are `qwen/qwen3.8-27b`, `openai/gpt-oss-20b`, and `openai/gpt-oss-120b`. Model availability and rate limits can change. Check your Groq account and its pricing before enabling any paid plan. The local limit counts attempted requests, including failed ones, and resets using the machine's local date. It does not limit tokens, control other applications, or guarantee your Groq bill will be zero.

Run `sellbird status --check` from your activated environment to check local configuration and key presence. This does not contact Groq or verify the key. Actual use requires a successful API request; check your Groq console for account access and usage. Restart any running Sellbird process after changing its configuration.

Prompts and relevant business data sent to the model are processed by Groq. Review Groq's data policies before using sensitive information. Email remains controlled by the existing channel settings and approval flow.
