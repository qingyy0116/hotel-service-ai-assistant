"""仓库根入口：启动服务与验收脚本继续 `import app`。"""
from backend.app import *  # noqa: F403
from backend.app import main

if __name__ == "__main__":
    main()