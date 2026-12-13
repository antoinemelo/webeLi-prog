import { minimalSetup } from "codemirror";
import { Decoration, EditorView, lineNumbers, highlightActiveLine, keymap } from "@codemirror/view";
import { StateEffect, StateField } from "@codemirror/state";
import { autocompletion, closeBrackets, closeBracketsKeymap, completionKeymap } from "@codemirror/autocomplete";
import { searchKeymap } from "@codemirror/search";
export const markErrorLine = StateEffect.define();
const errorLine = StateField.define({
  create: () => Decoration.none,
  update(mark, transaction) {
    for (const effect of transaction.effects) {
      if (effect.is(markErrorLine)) return effect.value == null ? Decoration.none :
        Decoration.set([Decoration.line({class:"tec-error-line"}).range(effect.value)]);
    }
    return transaction.docChanged ? Decoration.none : mark;
  },
  provide: field => EditorView.decorations.from(field)
});
export const setup = [minimalSetup, lineNumbers(), highlightActiveLine(), errorLine, closeBrackets(),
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

const embeddedModes={script:jsStream,style:cssStream};
const embeddedEnd={script:/<\/script(?=[\s/>])/ig,style:/<\/style(?=[\s/>])/ig};
const copyStreamState=(mode,state)=>mode.copyState?mode.copyState(state):
  Object.fromEntries(Object.entries(state).map(([key,value])=>[key,Array.isArray(value)?value.slice():value]));

const mixedHtmlStream={
  startState:unit=>({markup:htmlStream.startState(unit),unit,embedded:null}),
  copyState(state){
    return {...state,markup:copyStreamState(htmlStream,state.markup),
      inner:state.embedded?copyStreamState(embeddedModes[state.embedded],state.inner):null,line:null};
  },
  token(stream,state){
    if(state.embedded){
      if(stream.sol() || state.line!==stream.string){
        state.line=stream.string;
        const end=embeddedEnd[state.embedded];
        end.lastIndex=stream.pos;
        state.limit=end.exec(stream.string)?.index ?? stream.string.length;
      }
      if(stream.pos<state.limit){
        const full=stream.string;
        if(state.limit<full.length)stream.string=full.slice(0,state.limit);
        try{return embeddedModes[state.embedded].token(stream,state.inner);}
        finally{stream.string=full;}
      }
      state.embedded=null;state.inner=null;
    }
    const tag=state.markup.tagName?.toLowerCase();
    const style=htmlStream.token(stream,state.markup);
    if((tag==='script' || tag==='style') && stream.current()==='>' && state.markup.context?.tagName.toLowerCase()===tag){
      state.embedded=tag;state.inner=embeddedModes[tag].startState(state.unit);state.line=null;
    }
    return style;
  }
};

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
  html:mixedHtmlStream, css:cssStream, javascript:jsStream, python:pythonStream, sql:sqlStream, markdown:markdownStream
}).map(([key,mode])=>[key,StreamLanguage.define(mode)]));

export { workshopHighlighter, workshopWords } from "./palette.mjs";
