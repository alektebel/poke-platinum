#!/bin/sh
# Start Juan (4B) on the graphics card, on port 8095, for FAST_MODEL=juan. Stop it with: tools/juan.sh stop
# Needs in ~/.local/share/juan: Qwen3-4B-Instruct-2507-Q6_K.gguf and juan-mini-4b-lora-f16.gguf (the LoRA of
# huggingface.co/sergiogmn/juan-mini-4b through llama.cpp's convert_lora_to_gguf.py). LLAMA_SERVER is the program to run it with.
DIR=${JUAN_DIR:-$HOME/.local/share/juan} L=$HOME/.local/ollama/lib/ollama
pkill -f "llama-server -m Qwen3-4B-Instruct-2507-Q6_K.gguf" && sleep 1
[ "$1" = stop ] && exit 0
cd "$DIR" || exit 1
LD_LIBRARY_PATH=$L:$L/cuda_v13 GGML_BACKEND_PATH=$L/cuda_v13/libggml-cuda.so setsid nohup "${LLAMA_SERVER:-$L/llama-server}" -m Qwen3-4B-Instruct-2507-Q6_K.gguf \
  --lora juan-mini-4b-lora-f16.gguf -ngl 99 -c 12288 -np 2 --host 127.0.0.1 --port 8095 > "$DIR/server.log" 2>&1 &
i=0
until curl -s -m 2 localhost:8095/health | grep -q '"ok"'; do i=$((i+1)); [ $i -gt 60 ] && { tail -3 "$DIR/server.log"; exit 1; }; sleep 1; done
curl -s localhost:8095/lora-adapters | grep -q juan-mini && echo "Juan is ready on port 8095"
