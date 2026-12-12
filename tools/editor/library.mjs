import { minimalSetup } from "codemirror";
import { lineNumbers, highlightActiveLine, keymap } from "@codemirror/view";
import { autocompletion, closeBrackets, closeBracketsKeymap, completionKeymap } from "@codemirror/autocomplete";
import { searchKeymap } from "@codemirror/search";
export const setup = [minimalSetup, lineNumbers(), highlightActiveLine(), closeBrackets(),
  autocompletion(), keymap.of([...closeBracketsKeymap, ...completionKeymap, ...searchKeymap])];
export { EditorState } from "@codemirror/state";
export { EditorView, keymap } from "@codemirror/view";
export { indentWithTab } from "@codemirror/commands";
export { indentUnit, syntaxTree, syntaxHighlighting } from "@codemirror/language";
export { setDiagnostics, linter } from "@codemirror/lint";
export { html } from "@codemirror/lang-html";
export { css } from "@codemirror/lang-css";
export { javascript } from "@codemirror/lang-javascript";
export { markdown } from "@codemirror/lang-markdown";
export { python } from "@codemirror/lang-python";
export { sql, SQLite } from "@codemirror/lang-sql";
export { classHighlighter } from "@lezer/highlight";
import { StreamLanguage } from "@codemirror/language";
import { html as htmlStream } from "@codemirror/legacy-modes/mode/xml";
import { css as cssStream } from "@codemirror/legacy-modes/mode/css";
import { javascript as jsStream } from "@codemirror/legacy-modes/mode/javascript";
import { python as pythonStream } from "@codemirror/legacy-modes/mode/python";
import { standardSQL as sqlStream } from "@codemirror/legacy-modes/mode/sql";
export { Compartment } from "@codemirror/state";

// Bound Markdown parsing to a line even when a document is a single long paragraph.
const markdownStream = {
  startState: () => ({fence:""}),
  token(stream,state) {
    if(stream.sol()){
      const fence=stream.match(/^ {0,3}(`{3,}|~{3,})(.*)$/);
      if(fence){
        if(!state.fence) state.fence=fence[1];
        else if(fence[1][0]===state.fence[0] && fence[1].length>=state.fence.length && !fence[2].trim()) state.fence="";
        return "meta";
      }
      if(state.fence){stream.skipToEnd();return "string";}
      if(stream.match(/^ {0,3}#{1,6}\s+.*/)) return "heading";
    }
    if(stream.match(/^`[^`]*`/)) return "string";
    if(stream.match(/^\[[^\]]+\]\([^)]*\)/)) return "link";
    stream.match(/^[^`\[]+/) || stream.next();
    return null;
  }
};
export const largeLanguages = Object.fromEntries(Object.entries({
  html:htmlStream, css:cssStream, javascript:jsStream, python:pythonStream, sql:sqlStream, markdown:markdownStream
}).map(([key,mode])=>[key,StreamLanguage.define(mode)]));
