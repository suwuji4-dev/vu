function tick(nodes, force) {
  for (const node of nodes) {
    force(node);
  }
}
