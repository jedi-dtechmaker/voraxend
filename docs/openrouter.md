# OpenRouter

OpenRouter hosts models online. Create an account and an API key at [OpenRouter](https://openrouter.ai/keys), then add the key to your existing `.env` file:

```dotenv
OPENROUTER_API_KEY=your_openrouter_api_key_here
```

Keep the key private; do not paste it into a terminal command or share it in chat. Select OpenRouter in `sellbird.local.yaml` if that file exists; otherwise use `sellbird.yaml`:

```yaml
brain:
  provider: openrouter
  model: openrouter/free
  openrouter_daily_calls: 50
```

The free router selects an available free model for each request, so the model and provider can vary. Explicit free model IDs in `organization/model:free` format are also accepted. Check [OpenRouter's free models](https://openrouter.ai/collections/free-models/) for current availability and limits. The local daily cap counts attempted requests, including failures; it does not control usage from other applications. One email may require more than one request. Free models can still have rate limits or be unavailable.

Run `sellbird status --check` to check local configuration and key presence. It does not verify the key or model access; those require a successful request. Restart any running Sellbird process after changing its configuration.

Prompts and relevant business data are sent to OpenRouter and its model providers. Review their data policies before sending sensitive information. Switching providers does not change the email approval settings, and Sellbird does not automatically fall back to another AI provider.
