# Qwen GGUF prompt token budget

Count one authorized UTF-8 text file of up to 8 KiB with the exact pinned Qwen vocabulary. The CPU-only tokenizer runs with the model's vocabulary and skips generation. The same synthetic Arabic and English text produced 17 tokens here and 16 using F1's OpenAI `o200k_base` encoder. A cap of 16 therefore fails for Qwen.

- llama.cpp `b13000`, source `8b8de44c287ae2390adbb7a6d7e251f514602c43`, MIT. Use the official Linux x64 archive SHA-256 `a36d4c8c7e7cd80f6bef6d99289a6141d5adc6810c3854eaf3e0fe193179ed7a`. [Release asset](https://github.com/ggml-org/llama.cpp/releases/download/b13000/llama-b13000-bin-ubuntu-x64.tar.gz) · [Tokenizer source](https://github.com/ggml-org/llama.cpp/blob/8b8de44c287ae2390adbb7a6d7e251f514602c43/tools/tokenize/tokenize.cpp#L142-L185) · [MIT license](https://github.com/ggml-org/llama.cpp/blob/8b8de44c287ae2390adbb7a6d7e251f514602c43/LICENSE)
- Qwen2.5-0.5B-Instruct-GGUF Q4_K_M, source `9217f5db79a29953eb74d5343926648285ec7e67`, Apache-2.0. Use blob SHA-256 `74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db`. [Publisher revision](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/tree/9217f5db79a29953eb74d5343926648285ec7e67)

The checker verifies both complete artifact fingerprints before running, copies six fixed archive members into a temporary directory, and invokes the vocabulary-only tokenizer with a scrubbed environment and offline mode. Input bytes travel through standard input and the receipt contains counts only. Use Linux x86_64 with reviewed host libraries inside a network-isolated sandbox.

```sh
python3 -I -B scripts/probe_qwen_gguf_token_budget.py /path/to/llama-archive.tar.gz /path/to/qwen.gguf
```
