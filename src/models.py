"""Cấu trúc dữ liệu dùng chung; giữ liên kết từ chunk về nguồn/trang."""
from dataclasses import dataclass, field, asdict
from typing import Any


@dataclass
class DocumentPage:
    document_id: str
    source: str
    page: int
    text: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class Chunk:
    chunk_id: str
    document_id: str
    source: str
    page: int
    text: str
    metadata: dict[str, Any] = field(default_factory=dict)

    def flat_metadata(self) -> dict[str, Any]:
        """Metadata phẳng (chỉ giá trị scalar) để lưu vào Chroma."""
        meta = {"document_id": self.document_id, "source": self.source, "page": self.page}
        for key, value in self.metadata.items():
            if value is None:
                continue
            meta[key] = value
        return meta

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
