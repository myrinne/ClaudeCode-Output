#!/bin/sh
# sh siapkan.sh <video asli.mp4> <folder kerja>  -> potongan layar EHR di <folder kerja>/w, efek suara di <folder kerja>/sfx
# Lalu: uv run --no-project --with edge-tts python tts.py ; python build.py gadis <folder kerja>/w
V="$1"; K="$2"; mkdir -p "$K/w"; cp -r sfx "$K/"
x(){ mkdir -p "$K/w/$1"; ffmpeg -v error -y -ss $2 -to $3 -i "$V" -vf "crop=$4,scale=1320:-2:flags=lanczos,unsharp=5:5:0.5" -q:v 2 "$K/w/$1/%04d.jpg"; }
x s1 10.9 18.3 1018:410:93:93; x s2 19.9 25.3 1094:440:93:93; x s3 26.7 30.2 1094:440:93:93; x s4 31.0 36.2 1094:440:93:93
x s5 38.0 43.2 1094:440:93:93; x s6 45.0 47.75 1094:440:93:93; x s7 49.0 50.2 1094:440:93:163
