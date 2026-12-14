# StreamCheck · C 文件流关闭遗漏检测器

StreamCheck 在编译前检查 C 源码，指出文件流的打开位置、可能漏关的位置以及通向告警的分支。Clang 负责预处理和语法解析，Python 标准库实现控制流图、数据流求解、别名跟踪、关闭摘要和路径重建。分析过程中无需执行被检查的程序。

[课程报告（PDF）](output/pdf/StreamCheck.pdf) 给出了控制流图、抽象域、收敛过程、实验方法及误差分析。

## 快速复现

进入解压后的 `StreamCheck` 目录。需要 Python 3.10 或更高版本，以及能解析 `#include <stdio.h>` 的 Clang。实测环境为 Windows、Python 3.12.7、Clang 12.0.1（MinGW）。无需安装第三方 Python 包。

```console
python --version
clang --version
python -m streamcheck examples/records.c
python -m streamcheck examples/records_fixed.c
```

第一条分析命令应返回退出码 1。第 5 行打开流，第 6 行排除打开失败，第 10 行读入一个整数，第 11 行发现负数，随后第 12 行直接返回，绕过第 15 行的关闭操作。第二条命令应返回 0。修复版先记录错误码，再跳转到 `cleanup` 关闭文件。

| 结果 | 含义 |
| --- | --- |
| `FL001` | 到达显式返回或函数末尾时，仍有本函数负责关闭的文件流 |
| `FL002` | 覆盖赋值、丢弃返回值或离开作用域后，打开的流失去最后一个局部引用 |
| 退出码 0 / 1 / 2 | 分别表示完成且无告警、完成且有告警、参数或分析失败。批量输入取最高码 |

诊断中的行号与列号从 1 开始，列按源文件字节计数。每个“告警类型、打开位置、报告位置”组合保留一条抽象路径。路径中的普通整数条件可能互相矛盾，报告需要结合源码复核。

## 命令行

```console
python -m streamcheck --help
python -m streamcheck --json examples/records.c examples/records_fixed.c
python -m streamcheck --function count_records --dot records.dot examples/records.c
python -m streamcheck --no-summaries examples/aliases.c
python -m streamcheck examples/aliases.c
```

- 在 `--` 之后传递编译参数，例如 `python -m streamcheck main.c -- -Iinclude -DDEBUG=1`。默认语言为 C11。若 Clang 未加入 PATH，可在命令中指定 `--clang "完整的可执行文件路径"`。
- `--json` 输出 UTF-8 数组。每个文件包含 `file`、`summaries`、`states` 和 `diagnostics`。摘要中的参数下标从 0 开始。`states` 记录各函数正文求解时访问的“节点、状态”组合总数，摘要推导单独进行。失败文件包含 `file` 和 `error`。
- `--dot` 配合一个源文件及 `--function` 使用。图中红色标出告警位置，灰色标出未到达的节点，IN 为到达该节点的不同抽象状态数。装有 Graphviz 时可执行 `dot -Tsvg records.dot -o records.svg`。
- `--no-summaries` 关闭包装函数识别。在 `aliases.c` 中，`other` 和 `fp` 指向同一个流。关闭摘要能识别 `close_input(other)` 已经释放它。
- `--max-states N` 指定每次工作表求解的组合数上限，默认为 50000。超过上限就报告该文件分析失败，避免把未完成的分析当作无告警结果。

## 测试和实验

```console
python -m unittest discover -s tests -v
python benchmark.py
python benchmark.py --compare-clang
python tests/replay.py
```

自动化测试覆盖带标签样例、别名、循环不动点、摘要、路径、位置、宏、头文件过滤、DOT 和失败退出码。对照实验额外需要包含 `unix.Stream` 或 `alpha.unix.Stream` 的 Clang Static Analyzer。最后一条命令需要可链接 C 程序的本机工具链，它仅编译仓库自带的两个示例，用临时目录里的真实文件测量函数返回时的未关闭流数，随后清理文件。

`tests/cases.c` 中，`bad_` 和 `ok_` 分别标识存在漏关路径和预期安全的函数，额外带 `limit_` 的两个边界样例也计入统计。无前缀辅助函数只参与分析。评估单位为函数，每个函数收到至少一条漏关告警即判为阳性。标签仅由实验和测试脚本读取。

| 本机实测，32 个手工样例 | TP | FP | TN | FN | 精确率 | 召回率 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 禁用函数摘要 | 14 | 4 | 13 | 1 | 77.8% | 93.3% |
| 启用摘要（默认） | 14 | 1 | 16 | 1 | 93.3% | 93.3% |
| Clang 12 `alpha.unix.Stream` | 15 | 0 | 17 | 0 | 100.0% | 100.0% |

Clang 对照只计文件流泄漏告警。边界样例中，`limit_ok_complement` 的两个互补比较被分别取假，产生一处误报。`limit_bad_factory` 通过工厂函数取得新流，当前摘要只描述哪些实参会被关闭，因而漏报。数据集用于验证具体机制，指标只描述本组样例。

## 实现导读

| 模块 | 主要内容 |
| --- | --- |
| [frontend.py](streamcheck/frontend.py) | 调用 Clang 的 JSON AST 接口，过滤头文件中的定义，将字节偏移映射回源码 |
| [cfg.py](streamcheck/cfg.py) | 从后继反向构造语句级 CFG，回填 goto，计算离开作用域时要移除的局部变量 |
| [domain.py](streamcheck/domain.py) | 不可变环境、文件流对象和临时求值结果。同一位置的并存实例由可复用槽号区分 |
| [transfer.py](streamcheck/transfer.py) | 打开成功与失败、条件短路、赋值、别名、关闭与所有权转移 |
| [solver.py](streamcheck/solver.py) | 集合并、工作表、不动点、前驱回溯与过程间必关参数摘要 |
| [__main__.py](streamcheck/__main__.py) | 多文件命令行、文本诊断、JSON 和 DOT 导出 |
| [benchmark.py](benchmark.py) | 从手工标签计算混淆矩阵，按源码位置匹配 Clang 泄漏告警 |

## 建模范围

- 输入为主源文件中的 C 函数定义。每个翻译单元独立分析。直接调用 `fopen` 和 `tmpfile` 建立资源，`fclose` 解除关闭义务。函数返回文件流或存入非局部位置时按所有权转移处理。普通未知调用按借用处理。
- 支持局部直接赋值、同名变量遮蔽、判空、短路、条件表达式、循环、`break`、`continue`、普通标签及 `goto`。常规 `switch` 保留落空执行，入口保守枚举全部分支。表达式实参按源码顺序求值。
- 只对同一源文件内可直接解析的被调函数推导哪些指针参数在每个可达正常出口前都被关闭。间接调用、跨文件定义、新资源返回摘要、数组元素、字段和多级指针的精确别名关系均超出当前模型。含有复杂类型转换、宏、多处副作用、非局部跳转或扩展语法的程序可能发生误判或分析失败。
- 流关闭后从待关闭集合中移除。工具面向漏关，重复关闭、关闭后使用及关闭失败等问题超出检查范围。分析没有覆盖的函数可能没有告警，可用 `--function` 指定单个函数查看控制流图。

## 参考

- 课程讲义中的数据流分析、过程间分析、指针分析与控制流分析章节。
- [Clang AST 简介](https://clang.llvm.org/docs/IntroductionToTheClangAST.html)与 [Clang Static Analyzer 检查器说明](https://clang.llvm.org/docs/analyzer/checkers.html)。静态分析器检查器只在显式运行对照实验时使用。
