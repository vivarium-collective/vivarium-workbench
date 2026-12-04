// A just-enough DOM for the published-study panels' tests (not a test itself: scripts/run_js_tests.sh runs test_*.js).
// Elements keep their children, text, class, style and attributes; nothing parses or renders.
function fakeDocument() {
  function node(tag) {
    return {
      tag, children: [], style: {}, className: '', textContent: '',
      appendChild(child) { this.children.push(child); return child; },
    };
  }
  return { createElement: node };
}

/** A hidden host element, as the study page has it. */
function host(document) {
  const h = document.createElement('div');
  h.style.display = 'none';
  return h;
}

/** Every element under `node`, itself included. */
function all(node) {
  return [node, ...node.children.flatMap(all)];
}
function texts(node) {
  return all(node).map((n) => n.textContent).filter(Boolean);
}
function anchors(node) {
  return all(node).filter((n) => n.tag === 'a');
}

module.exports = { fakeDocument, host, all, texts, anchors };
