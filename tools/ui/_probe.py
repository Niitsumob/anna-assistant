"""执行器自测用的探针：打印中文、睡一会、按参数返回退出码。"""

import sys
import time

print("中文输出测试：开始", flush=True)
for i in range(3):
    print(f"line {i} - 含中文与符号 ✓", flush=True)
    time.sleep(0.12)
print("结束", flush=True)
sys.exit(1 if "--fail" in sys.argv else 0)
