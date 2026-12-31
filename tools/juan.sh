#!/bin/sh
# Start Juan on the graphics card, on port 8095:   tools/juan.sh        4B, for FAST_MODEL=juan
#                                                  tools/juan.sh 14b    14B, for FAST_MODEL=juan-14b (part of it runs on the processor)
#                                                  tools/juan.sh stop
# Needs a base model and Juan's LoRA through llama.cpp's convert_lora_to_gguf.py, both as GGUF:
#   ~/.local/share/juan      Qwen3-4B-Instruct-2507-Q6_K.gguf, juan-mini-4b-lora-f16.gguf   (huggingface.co/sergiogmn/juan-mini-4b)
#   ~/.local/share/juan-14b  Qwen3-14B-Q4_K_M.gguf, juan-14b-lora-f16.gguf                  (huggingface.co/sergiogmn/juan-14b)
# LLAMA_SERVER is the program to run them with; LAYERS is how many layers of the 14B go on the card (8 GB hold about 28 of 41).
L=$HOME/.local/ollama/lib/ollama
pkill -f "llama-server -m Qwen3-.*--lora juan-" && sleep 1
case $1 in
  stop) exit 0 ;;
  14b) DIR=$HOME/.local/share/juan-14b BASE=Qwen3-14B-Q4_K_M.gguf LORA=juan-14b-lora-f16.gguf FIT="-ngl ${LAYERS:-28} -c 8192 -np 1" ;;
  ""|4b) DIR=$HOME/.local/share/juan BASE=Qwen3-4B-Instruct-2507-Q6_K.gguf LORA=juan-mini-4b-lora-f16.gguf FIT="-ngl 99 -c 12288 -np 2" ;;
  *) sed -n 2,4p "$0"; exit 1 ;;
esac
cd "${JUAN_DIR:-$DIR}" || exit 1
LD_LIBRARY_PATH=$L:$L/cuda_v13 GGML_BACKEND_PATH=$L/cuda_v13/libggml-cuda.so setsid nohup "${LLAMA_SERVER:-$L/llama-server}" -m $BASE \
  --lora $LORA $FIT --host 127.0.0.1 --port 8095 > server.log 2>&1 &
i=0
until curl -s -m 2 localhost:8095/health | grep -q '"ok"'; do i=$((i+1)); [ $i -gt 120 ] && { tail -3 server.log; exit 1; }; sleep 1; done
curl -s localhost:8095/lora-adapters | grep -q "${LORA%-lora*}" && echo "${LORA%-lora*} is ready on port 8095"
