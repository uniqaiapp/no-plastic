// Reads {data, texts:[[text, mode]]} on stdin, prints one {result, skeleton, html} per text. Used by tests/test_site.py.
var C = require("../site/checker.js");
var buf = "";
process.stdin.on("data", function (d) { buf += d; });
process.stdin.on("end", function () {
  var inp = JSON.parse(buf);
  C.setData(inp.data);
  var out = inp.texts.map(function (t) {
    var r = C.lint(t[0], t[1]);
    return { result: r, skeleton: C.skeleton(r), html: C.renderResult(r) };
  });
  process.stdout.write(JSON.stringify(out));
});
