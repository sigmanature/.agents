# 术语表（Linux 内核内存管理方向的述职 PPT）

在一份材料里，一个概念只用一种叫法。第一次出现时写全称，之后用简称。

| 概念 | 统一写法 | 不要写成 |
|---|---|---|
| 匿名页的 16KB 大页 | 16KB mTHP | 匿名大页、匿名 mTHP（可省略"匿名"） |
| 文件页的大页 | 文件 large folio | 文件大页、16KB 文件 folio |
| 不区分匿名和文件时 | 大页 | 大 folio |
| 阶数 | 0 阶页、2 阶页 | order-0 页面、order-2 页面（英文只保留在数据表和指标名里） |
| direct reclaim | 直接回收 | direct reclaim |
| kswapd 的 CPU 耗时 | 后台回收负载（首次出现时注明"指 kswapd 的 CPU 耗时"） | kswapd 负载、回收开销 |
| P90 冷启动 | 长尾（P90）冷启动耗时 | 尾部延迟 |
| 与 Google、Arm 的双周会 | 技术同步 | 国际技术会议、峰会 |
| 对比基线 | 注明是 mainline、4KB 基线还是 0 阶页基线 | 只写"基线" |

## 使用说明

- 英文人名、项目名、函数名保持原样（David Hildenbrand、kfragd、thp_vma_suitable_orders）。
- 人名拼写需核对：David Hildenbrand、Ryan Roberts、Kalesh Singh。
- 这份表按本项目的实际用词写成，换项目时需要改。
