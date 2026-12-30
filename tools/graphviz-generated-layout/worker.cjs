/* SPDX-License-Identifier: MIT */
"use strict";

const { createHash } = require("node:crypto");
const { instance } = require("/viz.cjs");
const ID = /^[a-z][a-z0-9_]{0,30}$/;
const VERSION = "16.1.0";

function graphModel(raw) {
  if (!raw || typeof raw !== "object" || Object.keys(raw).sort().join(",") !== "edges,nodes") {
    throw new Error();
  }
  const { nodes, edges } = raw;
  if (!Array.isArray(nodes) || nodes.length < 1 || nodes.length > 24 ||
      !nodes.every((node) => typeof node === "string" && ID.test(node)) ||
      !Array.isArray(edges) || edges.length > 48) {
    throw new Error();
  }
  const declared = new Set(nodes);
  if (declared.size !== nodes.length || !edges.every((pair) =>
    Array.isArray(pair) && pair.length === 2 && pair.every((node) => declared.has(node)))) {
    throw new Error();
  }
  const orderedEdges = edges.map(([from, to]) => from + " " + to).sort();
  if (new Set(orderedEdges).size !== edges.length) {
    throw new Error();
  }
  return { nodes: nodes.slice().sort(), edges: orderedEdges };
}

function generateDot(model) {
  const DOT = [
    "digraph F1 {",
    "graph [rankdir=LR];",
    'node [shape=box, fixedsize=true, width=0.5, height=0.25, label=""];',
    ...model.nodes.map((node) => '\"' + node + '\";'),
    ...model.edges.map((edge) => {
      const [from, to] = edge.split(" ");
      return '\"' + from + '\" -> \"' + to + '\";';
    }),
    "}",
  ];
  return DOT.join("\n");
}

function plainId(value) {
  if (typeof value !== "string") throw new Error();
  const id = value.startsWith('\"') && value.endsWith('\"') ? value.slice(1, -1) : value;
  if (!ID.test(id)) throw new Error();
  return id;
}

function measure(output) {
  const lines = output.trimEnd().split("\n");
  const graph = lines.shift().split(/\s+/);
  if (graph[0] !== "graph" || graph.length !== 4 || lines.pop() !== "stop" ||
      !graph.slice(1).every((value) => Number.isFinite(Number(value)) && Number(value) > 0)) {
    throw new Error();
  }
  const nodes = [];
  const edges = [];
  for (const line of lines) {
    const parts = line.split(/\s+/);
    if (parts[0] === "node" && parts.slice(2, 6).length === 4 &&
        parts.slice(2, 6).every((value) => Number.isFinite(Number(value)))) {
      nodes.push(plainId(parts[1]));
    } else if (parts[0] === "edge") {
      const points = Number(parts[3]);
      const coordinates = parts.slice(4, 4 + 2 * points);
      if (!Number.isInteger(points) || points < 1 || coordinates.length !== 2 * points ||
          !coordinates.every((value) => Number.isFinite(Number(value)))) throw new Error();
      edges.push(plainId(parts[1]) + " " + plainId(parts[2]));
    } else {
      throw new Error();
    }
  }
  return { nodes: nodes.sort(), edges: edges.sort(), width: Number(graph[2]), height: Number(graph[3]) };
}

async function main() {
  let buffer = "";
  process.stdin.setEncoding("utf8");
  for await (const chunk of process.stdin) {
    buffer += chunk;
    if (buffer.length > 16384) throw new Error();
  }
  const model = graphModel(JSON.parse(buffer));
  const viz = await instance();
  if (viz.graphvizVersion !== VERSION) throw new Error();

  const dot = generateDot(model);
  const options = {engine: "dot", format: "plain"};
  const plain = viz.renderString(dot, options);
  const inventory = measure(plain);
  if (plain !== viz.renderString(dot, options) ||
      JSON.stringify(inventory.nodes) !== JSON.stringify(model.nodes) ||
      JSON.stringify(inventory.edges) !== JSON.stringify(model.edges)) {
    throw new Error();
  }

  const [expectedNodes, expectedEdges] = process.argv.slice(2).map(Number);
  const matches = inventory.nodes.length === expectedNodes && inventory.edges.length === expectedEdges;
  console.log(JSON.stringify({
    status: matches ? "passed" : "mismatch",
    graphviz_version: VERSION,
    engine: "dot",
    nodes: inventory.nodes.length,
    edges: inventory.edges.length,
    width_inches: inventory.width,
    height_inches: inventory.height,
    byte_stable: true,
    layout_sha256: createHash("sha256").update(plain).digest("hex"),
  }));
  process.exitCode = matches ? 0 : 1;
}

main().catch(() => {
  console.log(JSON.stringify({status: "refused", reason: "graph input or layout receipt outside reviewed scope"}));
  process.exitCode = 2;
});
