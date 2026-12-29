# Model configuration

Open Zotero settings and select Agent for Research. Under model services, add a provider, enter its API key and supply a base URL when needed. Leaving the key field blank keeps a previously stored key.

In chat models, search by name or model ID, use Enter to search immediately, or fetch the provider's full list. The search accepts differences in capitalization, spacing and common model-ID separators. Results come from the selected provider. If it does not expose a model list, you can enter an exact ID manually.

Choose **Add and test selected models**, then select a model in the chat box. The save-and-test action makes a small billable provider request. Selecting another configured model in an existing chat uses that model's own connection and key on the next turn.

Known context windows and maximum outputs come from the bundled capacity catalog. The model card identifies any missing field and any existing manual override. Advanced settings provide optional overrides and the source for catalog values. Models with incomplete capacity information can be saved and completed before use.

Embedding is optional for reading text PDFs and keyword retrieval. Configure a compatible embedding service for vector search. Preserve the embedding model when reusing its existing vector index. A separate reranker is also optional.

## Local Qwen retrieval on Apple Silicon

Keep your existing chat model. These two optional services handle document retrieval. Chat and OCR have independent privacy settings. If you already have a vector index, keep its embedding model unless you plan to rebuild the index.

Install llama.cpp with `brew install llama.cpp`. Download the [community Qwen3 reranker conversion](https://huggingface.co/Voodisss/Qwen3-Reranker-0.6B-GGUF-llama_cpp/resolve/main/Qwen3-Reranker-0.6B.Q8_0.gguf) and the [Qwen3 embedding model](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B-GGUF/resolve/main/Qwen3-Embedding-0.6B-Q8_0.gguf) to `~/Downloads`. Run each command in a separate Terminal tab and leave both running while using retrieval.

```sh
llama-server -m "$HOME/Downloads/Qwen3-Reranker-0.6B.Q8_0.gguf" \
  --alias Qwen/Qwen3-Reranker-0.6B --host 127.0.0.1 --port 8081 \
  -ngl 99 -c 8192 -np 4 -b 2048 -ub 2048 --reranking
```

```sh
llama-server -m "$HOME/Downloads/Qwen3-Embedding-0.6B-Q8_0.gguf" \
  --alias Qwen/Qwen3-Embedding-0.6B --host 127.0.0.1 --port 8082 \
  -ngl 99 -c 8192 -np 4 -b 2048 -ub 2048 --embedding --pooling last
```

Under **Settings → Agent for Research → Model services**, create two custom OpenAI-compatible services. Enter `local` as the API key for each. This placeholder satisfies the plugin's key requirement. The servers listen only on the local machine and do not require authentication.

| Document processing setting | Base URL | Model ID |
| --- | --- | --- |
| Literature retrieval and reranking | `http://127.0.0.1:8081/v1` | `Qwen/Qwen3-Reranker-0.6B` |
| Literature embeddings | `http://127.0.0.1:8082/v1` | `Qwen/Qwen3-Embedding-0.6B` |

1. Under **Document processing**, expand **Add model manually** for each setting. Select its service and enter the matching model ID. The plugin appends `/rerank` or `/embeddings` to the base URL.
2. Click **Use this model**, then **Save and test**. Both connections should succeed. The embedding test should report 1,024 dimensions.
3. Turn on both switches. A successful connection test can leave embeddings paused. Check that reranking shows **Enabled** and embeddings leave **Paused** before expecting indexing to start.
