## 提交信息(commit message)规范

1. 标题: 祈使句(用 add/fix/avoid, 不用 added), 结尾无句号, 约 50 字符,
   最长不超过 72; 已带 `f2fs:`/`mm:` 等前缀时不得重复堆叠。
2. 标题下空一行再写正文; 正文讲清 WHY(为什么需要这改动)与 WHAT(改了什么),
   不要逐行复述 diff。
3. 一句一意; 每句至多一个从句; 禁止 filler("It is worth noting"、"Additionally"、
   "Moreover")与"relies on …, which …"式套娃。
4. trailer(Signed-off-by/Reviewed-by/Fixes/Cc/Link/Reported-by 等)必须原样保留、
   一行一个, 不得改写、合并或删除。
5. 正文按 72 列换行; 已符合规范的提交信息不得为了改而改。
