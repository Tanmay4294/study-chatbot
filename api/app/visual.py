import re
from typing import Literal
from uuid import UUID
from pydantic import BaseModel, Field, model_validator
from graphviz import Digraph, escape

Kind = Literal[
    "mindmap", "flowchart", "architecture", "process", "comparison", "datastructure"
]


class Node(BaseModel):
    id: str = Field(min_length=1, max_length=100)
    label: str = Field(min_length=1, max_length=150)
    group: str | None = Field(default=None, max_length=100)


class Edge(BaseModel):
    source: str = Field(min_length=1, max_length=100)
    target: str = Field(min_length=1, max_length=100)
    label: str = Field(default="", max_length=150)
    chunk_id: UUID


class Graph(BaseModel):
    kind: Kind
    nodes: list[Node] = Field(min_length=2, max_length=40)
    edges: list[Edge] = Field(max_length=100)

    @model_validator(mode="after")
    def unique_ids(self):
        if len({n.id for n in self.nodes}) != len(self.nodes):
            raise ValueError("Node IDs must be unique")
        return self


def supported_edges(nodes, edges, allowed_chunks):
    ids = {n.id for n in nodes}
    return [
        e
        for e in edges
        if e.source in ids
        and e.target in ids
        and e.source != e.target
        and e.chunk_id in allowed_chunks
    ]


def to_svg(graph):
    dot = Digraph(engine="twopi" if graph.kind == "mindmap" else "dot")
    dot.attr(rankdir="LR", bgcolor="transparent")
    dot.attr("node", shape="box", style="rounded", fontname="Helvetica")
    for n in graph.nodes:
        dot.node(escape(n.id), label=escape(n.label))
    for e in graph.edges:
        dot.edge(escape(e.source), escape(e.target), label=escape(e.label))
    return dot.pipe(format="svg").decode("utf-8")


def text_outline(graph):
    labels = {n.id: n.label for n in graph.nodes}
    lines = [
        labels[e.source]
        + " → "
        + labels[e.target]
        + (" (" + e.label + ")" if e.label else "")
        for e in graph.edges
    ]
    connected = {e.source for e in graph.edges} | {e.target for e in graph.edges}
    lines.extend("Concept: " + n.label for n in graph.nodes if n.id not in connected)
    return "\n".join(lines)


def normalize(label):
    value = re.sub(r"[^\w\s]", "", label.casefold())
    value = " ".join(value.split())
    return (
        value[:-1]
        if value.endswith("s") and not value.endswith("ss") and len(value) > 3
        else value
    )
