# 归档的一次性脚本

这里放的是《龙门客栈》项目早期**为单次拍摄手写**的脚本，已经被正式入口取代：

```powershell
# 现在的做法
python -m h3 project show dragon-inn
python -m h3 project run dragon-inn --from 5 --limit 4
```

它们被归档而不是删除，是因为里面记着当时的镜头设计、返工过程和踩坑顺序；
但**不要**再把它们当作可复现的入口：

- `dragon_inn_relay.py`（532 行）是项目模式的前身，提示词和
  `h3/projects/dragon_inn.py` 是同一批内容的两份拷贝，已经在漂；
- 其余 `dragon_inn_*.ps1` / `shot*_v2.py` 都是一次性返工脚本，
  路径是写死的（`C:\Users\26401\...`），只在本机当时可跑。

新脚本请一律走 `h3` 子命令；需要新题材就加 `h3/projects/<name>.py`。
