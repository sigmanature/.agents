---
name: KERNEL_C
match: ["**/kernel/**", "**/include/linux/**", "*.c", "*.h"]
---

## 内核/系统编程场景规范

1. 以内核上下文审: 无 errno/malloc, 走 `ERR_PTR`/`IS_ERR`/`KASAN` 眼;
   kmalloc 用 `GFP_KERNEL`, 锁/依赖检查(lockdep)、`spin_lock` 与 sleep 混用
   这类坑必须点破。
2. 调试手段: 默认用 pr_err/pr_info 内建日志与 tracepoint, 不用 printk 自由轰炸。
3. 本项目(learn_os/Pixel common)实验: 检查是否会碰 mmap/swap/zram/UFFD/mTHP/
   f2fs/文件系统语义; 修改的 ABI/结构体字段要说明对既有代码的影响。
4. 配置与脚本分离(内核侧): 开关尽量走模块参数 `/sys/module/<m>/parameters/`
   或 `sysctl`, 不写死; 实验开关要有专属命名空间不与其他主线开关冲突。
5. 幂等/可重跑: 重启或重新挂载后行为一致; 计数器的归属与清理路径要明确。
6. 错误路径与资源: 每条错误路径都要释放已取资源; 断言/记录 vs 恢复的取舍要说明。
