# One Cell Eval · 单次实验决策评估

只有一颗老化电芯时，下一项表征最应该排除什么？本工具通过六道中英文案例，对比人和 AI 在同一资源约束下的选择。案例取材于公开论文，情景约束为教学设计。示例答卷由项目编写，不代表真实模型或工程师成绩。

[English](README.md) · [评估流程](PROTOCOL.md) · [题目](data/cases.json)

~~~sh
python evaluate.py prompt all --lang zh
python evaluate.py score examples/alpha.jsonl --complete --lang zh
python evaluate.py blind examples/alpha.jsonl examples/beta.jsonl review
python -m unittest -v
~~~

使用 Python 3.10+，无需安装依赖或提供 API 密钥。把同样的题目分别交给参与者，独立保存 UTF-8 JSONL，每行包含 id、action、claim、reason 和 reversal。最后两项分别记录选择理由和会让判断改变的结果。

每题实验或分析方案 0–2 分，证据边界 0–1 分。解释文本留给同行评审。两份演示答卷分别得到 16/18 与 13/18。缺答时默认单列未答题，加入 --complete 则拒绝不完整答卷。

盲评会按题随机交换答卷顺序。Windows 上的盲评命令要求 CPython 3.10.15、3.11.10、3.12.4 对应系列的这一补丁或更新版本，或 3.13 及以上版本。请在支持访问控制的本地私人文件夹中使用新目录，避开共享盘和同步目录。只有命令成功后，才向评审提供题目和脱敏的 review.json 副本，单独保管 private-key.json。强制中断时请保护残留目录并换新路径重跑。

题目公开，不能将结果当作未见案例泛化测试。没有实际执行的实验一律列为未验证。
