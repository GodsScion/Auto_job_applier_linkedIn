# `config/secrets.py` — login and AI

Your LinkedIn credentials and the optional AI setup. Also available in the **Account** tab
of the control panel.

## LinkedIn login (optional)

| Setting | What it is |
|---|---|
| `username` | Your LinkedIn username/email |
| `password` | Your LinkedIn password |

**Both are optional.** Chrome 136 and newer requires automation to use a separate local
Chrome profile, so the tool does not reuse your normal Chrome profile. The automation
profile is kept between runs. If it is not already signed in, log in once in the Chrome
window; **Continue with Google** works, and you do not need a LinkedIn password.

The settings files stay on disk, but the bot interacts with LinkedIn through your signed-in
Chrome session and sends application answers and any uploaded resume to LinkedIn as part of
applying. When AI is enabled, the job description, company information, application
question, and configured `user_information_all` may be sent to the selected AI provider.
Check that provider's data handling terms before enabling AI.

## AI setup (optional)

AI is **off by default**. When it is on, it can draft answers to eligible application
questions and extract skills from a job description. It does not decide which jobs are
eligible or whether external application links are opened. It needs either a paid API key or
a local model server, which is why it stays off.

The AI layer is provider-agnostic — it is built on **LangChain + LangGraph**, so one set of
options covers every provider.

| Setting | What it is |
|---|---|
| `use_AI` | Master switch. `True` or `False` |
| `ai_provider` | `"openai"`, `"gemini"`, or `"deepseek"`. Use `"openai"` for OpenAI **or any OpenAI-compatible server**, including local ones like [Ollama](https://ollama.com/), [LM Studio](https://lmstudio.ai/) and vLLM. `"deepseek"` also behaves like `"openai"`. `"gemini"` uses your Google API key and ignores `llm_api_url` |
| `llm_model` | The model name your provider offers. OpenAI: `"gpt-4o-mini"`, `"gpt-4o"`, `"gpt-5-mini"`. Local: `"llama-3.2-3b-instruct"`, `"qwen2.5:latest"`. Gemini: `"gemini-2.5-flash"`, `"gemini-2.5-pro"` |
| `llm_api_key` | Your provider's API key. For local servers any placeholder works — leave it as `"not-needed"` |
| `llm_api_url` | Base URL of the server. Used by the `"openai"` provider family only. OpenAI: `"https://api.openai.com/v1/"`. LM Studio: `"http://localhost:1234/v1/"`. Ollama: `"http://localhost:11434/v1/"`. DeepSeek: `"https://api.deepseek.com/v1"` |
| `llm_temperature` | Sampling temperature. Leave as `None` to use the model's own default — **some newer models only allow their default**. Set a number like `0` or `0.3` to override |

What the AI actually uses to answer questions comes from `user_information_all` in
[`config/questions.py`](config-questions.md#experience-and-profile).

To be told when an AI API connection fails, set `showAiErrorAlerts = True` in
[`config/settings.py`](config-settings.md).

---

[← Back to docs index](README.md) · [Configuration overview](configuration.md)
