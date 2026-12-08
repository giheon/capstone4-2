"""Private per-case records for V2 observations. Only model protocol version and beta headers are recorded."""

from __future__ import annotations

import base64
import json
import re
from pathlib import Path
from uuid import uuid4

from privframe.core.video.vlm.linked import canonical, digest


class Evidence:
    def __init__(self, root: Path | None, kind: str, target: str):
        self.path = None
        self.files = []
        if root is not None:
            safe_id = (
                target if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", target) else digest(target.encode())
            )
            self.path = Path(root) / kind / safe_id / uuid4().hex
            self.path.mkdir(parents=True, mode=0o700)
            (self.path / "images").mkdir(mode=0o700)
        self.kind, self.target = kind, target

    def write(self, name, value):
        if self.path is not None:
            (self.path / name).write_text(
                json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8"
            )

    def inputs(
        self, *, prompt, encoded, plan, descriptions, eligible_segments, schema, answer_schema, model, adapter
    ):
        self.files = []
        for i, (image, record) in enumerate(zip(encoded, plan, strict=True), 1):
            jpeg = base64.b64decode(image)
            name = f"images/{i:02d}.jpg"
            if self.path is not None:
                (self.path / name).write_bytes(jpeg)
            self.files.append({**record, "file": name, "sha256": digest(jpeg), "size_bytes": len(jpeg)})
        inputs = dict(
            kind=self.kind,
            target=self.target,
            prompt=prompt,
            images=self.files,
            schema=schema,
            answer_schema=answer_schema,
            **({"scene_descriptions": descriptions} if descriptions is not None else {}),
            eligible_segments=eligible_segments,
            selected_segments=sorted({image["segment_id"] for image in plan}),
            model=model,
            adapter=adapter,
            fixture=(adapter == "fixture"),
        )
        inputs["request_identity"] = digest(canonical(inputs).encode())
        self.write("input.json", inputs)

    def request(self, attempt, *, endpoint, body, headers=None):
        if self.path is None:
            return
        # Preserve the exact provider body and content order. Replace only the image
        # payload with a reversible file reference; JPEG bytes are written once.
        messages = []
        files = iter(self.files)
        for message in body["messages"]:
            content = []
            for block in message["content"]:
                if block["type"] == "image_url":
                    f = next(files)
                    content.append(
                        {
                            **block,
                            "image_url": {
                                **block["image_url"],
                                "url": {
                                    "$data_url": f["file"],
                                    "media_type": "image/jpeg",
                                    "sha256": f["sha256"],
                                },
                            },
                        }
                    )
                elif block["type"] == "image":
                    f = next(files)
                    content.append(
                        {
                            **block,
                            "source": {
                                **block["source"],
                                "data": {"$base64": f["file"], "sha256": f["sha256"]},
                            },
                        }
                    )
                else:
                    content.append(block)
            messages.append({**message, "content": content})
        self.write(
            f"request-{attempt + 1:02d}.json",
            dict(endpoint=endpoint, headers=headers or {}, body={**body, "messages": messages}),
        )

    def http_response(self, attempt, response):
        """Keep the actual Anthropic SDK request after serialization and the exact response text."""
        if self.path is None:
            return
        request = response.request
        # Only protocol-version and beta headers matter to model behavior.
        headers = {
            k: request.headers[k] for k in ("anthropic-beta", "anthropic-version") if k in request.headers
        }
        endpoint = request.url.copy_with(username=None, password=None, query=None, fragment=None)
        if "beta" in request.url.params:
            endpoint = endpoint.copy_add_param("beta", request.url.params["beta"])
        self.request(attempt, endpoint=str(endpoint), body=json.loads(request.content), headers=headers)
        self.write(
            f"response-{attempt + 1:02d}.json", dict(http_status=response.status_code, text=response.text)
        )

    def attempt(self, attempt, status, **details):
        if self.path is not None:
            with (self.path / "attempts.jsonl").open("a", encoding="utf-8") as handle:
                handle.write(
                    json.dumps(dict(attempt=attempt + 1, status=status, **details), ensure_ascii=False) + "\n"
                )
