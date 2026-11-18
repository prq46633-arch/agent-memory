# 映迹原项目离线版下载说明

Built with Llama

从 [GitHub Release](https://github.com/prq46633-arch/agent-memory/releases/tag/yingji-original-offline-20261114) 下载以下六个文件到同一目录。模型分卷为原 GGUF 的连续字节。

- `L2-yingji-original-offline-files.zip`
- `yingji-linux-amd64.tar`
- `DeepSeek-R1-Distill-Llama-8B-Q4_K_M.gguf.part01`
- `DeepSeek-R1-Distill-Llama-8B-Q4_K_M.gguf.part02`
- `DeepSeek-R1-Distill-Llama-8B-Q4_K_M.gguf.part03`
- `downloads.sha256`

在 Linux 下载目录校验并还原离线包：

```bash
sha256sum -c downloads.sha256
downloads="$PWD"
python3 -m zipfile -e L2-yingji-original-offline-files.zip .
cd L2-yingji-original-offline
mkdir -p images models
cp "$downloads/yingji-linux-amd64.tar" images/yingji-linux-amd64.tar
cat "$downloads/DeepSeek-R1-Distill-Llama-8B-Q4_K_M.gguf.part01" "$downloads/DeepSeek-R1-Distill-Llama-8B-Q4_K_M.gguf.part02" "$downloads/DeepSeek-R1-Distill-Llama-8B-Q4_K_M.gguf.part03" > models/DeepSeek-R1-Distill-Llama-8B-Q4_K_M.gguf
sha256sum -c SHA256SUMS
python3 start-native.py
```

部署要求与端口转发见 [上传与启动说明](README_上传与启动.md)。随包 DeepSeek 量化模型的版权与许可见 [模型许可](models/DeepSeek-Llama-LICENSES.txt)。
