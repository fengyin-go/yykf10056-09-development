"""业务路由汇总：所有模块共用一套资源路由，由领域服务完成分派。"""
from __future__ import annotations

from app.routers import business, resource

# 跨模块路径都是固定段，必须先于 resource 的 /{module}/{entry_id} 注册，
# 否则 /api/business/... 会被动态路径抢先匹配成 entry_id。
ROUTERS = [business, resource]
