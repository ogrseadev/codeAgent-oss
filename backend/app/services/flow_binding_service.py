import json
from collections import defaultdict
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, TypeAdapter, model_validator
from sqlalchemy import select, delete
from app.models import Symbol
from app.models.models import FlowBinding


class BindingSpec(BaseModel):
    file: str
    signature: str | None = None
    symbol: str | None = None
    transport: Literal["kafka", "queue", "callback", "scheduler", "rule"]
    channel: str = Field(min_length=1, max_length=255)
    direction: Literal["send", "receive"]

    @model_validator(mode="after")
    def unique_selector(self):
        if bool(self.signature) == bool(self.symbol):
            raise ValueError("须填写 signature 或 symbol 之一")
        return self


async def rebuild_bindings(db, repo_id, local_path):
    await db.execute(delete(FlowBinding).where(FlowBinding.repo_id == repo_id))
    root = Path(local_path).resolve()
    manifest = root / ".codeagent" / "flow-links.json"
    declarations = defaultdict(list)
    if manifest.exists():
        if not manifest.resolve().is_relative_to(root) or manifest.stat().st_size > 2_000_000:
            raise ValueError("flow-links.json 超出仓库范围或文件过大")
        for spec in TypeAdapter(list[BindingSpec]).validate_json(manifest.read_bytes()):
            declarations[spec.file, "signature" if spec.signature else "symbol", spec.signature or spec.symbol].append(spec)
    matches = defaultdict(list)
    query = select(Symbol.id, Symbol.file_path, Symbol.signature, Symbol.name, Symbol.start_line, Symbol.branch_conditions
                   ).where(Symbol.repo_id == repo_id)
    if not declarations:
        query = query.where(Symbol.branch_conditions.contains('"kafka.'))
    for sid, path, signature, name, line, raw in await db.execute(query):
        for event in json.loads(raw or "[]"):
            if event.get("kind") in ("kafka.send", "kafka.receive"):
                db.add(FlowBinding(repo_id=repo_id, symbol_id=sid, transport="kafka", channel=event["condition"],
                                   direction=event["kind"].split(".")[1], line=event["line"], evidence="Spoon"))
        for key in ((path, "signature", signature), (path, "symbol", name)):
            if key in declarations:
                matches[key].append((sid, line))
    for key, specs in declarations.items():
        if len(matches[key]) != 1:
            raise ValueError(f"flow-links.json 需唯一匹配符号 {key}")
        sid, line = matches[key][0]
        for spec in specs:
            db.add(FlowBinding(repo_id=repo_id, symbol_id=sid, transport=spec.transport, channel=spec.channel,
                               direction=spec.direction, line=line, evidence=".codeagent/flow-links.json"))
