// Semantic tokens share the colour vocabulary of the original workshop overlays.
import { tagHighlighter, tags, getStyleTags } from "@lezer/highlight";
import { syntaxTree } from "@codemirror/language";
import { Decoration, ViewPlugin } from "@codemirror/view";

export const workshopHighlighter = tagHighlighter([
  {tag:tags.tagName,class:"tec-tag"}, {tag:tags.attributeName,class:"tec-attribute"},
  {tag:tags.propertyName,class:"tec-property"}, {tag:tags.attributeValue,class:"tec-string"},
  {tag:tags.function(tags.variableName),class:"tec-function"}, {tag:tags.function(tags.propertyName),class:"tec-function"},
  {tag:tags.standard(tags.name),class:"tec-function"}, {tag:tags.monospace,class:"tec-code"},
  {tag:tags.heading1,class:"tec-h1"}, {tag:tags.heading2,class:"tec-h2"}, {tag:tags.heading3,class:"tec-h3"},
  {tag:tags.quote,class:"tec-quote"}, {tag:tags.processingInstruction,class:"tec-keyword"},
  {tag:tags.link,class:"tec-link"}, {tag:tags.list,class:"tec-list"}
]);

const pyWords = new Map([
  ...["print","input"].map(word=>[word,"red"]),
  ...["int","float"].map(word=>[word,"blue"]),
  ...["from","import","try","except","break","True","False","None"].map(word=>[word,"violet"])
]);
const sqlFunctions = /^(?:COUNT|SUM|AVG|MIN|MAX|ABS|ROUND|UPPER|LOWER|LENGTH|SUBSTR|COALESCE|IFNULL|RANDOM|DATE|TIME|DATETIME)$/i;
const marks = Object.fromEntries(["red","blue","violet","docstring","table"].map(
  role=>[role,Decoration.mark({class:"tec-word-"+role})]
));

// Only parsed, visible tokens are visited. Words inside comments and strings
// retain their enclosing colour, including during editing of large documents.
export function workshopWords(mode) {
  if (!["python","sql","javascript","html"].includes(mode)) return [];
  function ranges(view) {
    const tree=syntaxTree(view.state), result=[];
    for(const {from,to} of view.visibleRanges) {
      tree.iterate({from,to,enter(node){
        if(node.to<=from || node.from>=to || node.to===node.from || node.node.firstChild)return;
        const tokenTags=getStyleTags(node)?.tags || [];
        const is=tag=>tokenTags.some(t=>t.set.includes(tag));
        if(is(tags.comment))return;
        const doc=view.state.doc;
        if(is(tags.string)){
          if(mode==="python" && /^([rbuf]{0,2})("""|''')/i.test(doc.sliceString(node.from,Math.min(node.to,node.from+5))))
            result.push(marks.docstring.range(Math.max(from,node.from),Math.min(to,node.to)));
          return;
        }
        if(node.to-node.from>50)return;
        const text=doc.sliceString(node.from,node.to);
        let role;
        if(mode==="python")role=pyWords.get(text);
        if(mode==="sql"){
          if(sqlFunctions.test(text))role="red";
          else if(is(tags.name) && /\b(?:from|join|into|update|table(?:\s+if\s+(?:not\s+)?exists)?)\s+$/i.test(doc.sliceString(Math.max(0,node.from-48),node.from)))role="table";
        }
        if((mode==="javascript" || mode==="html") && is(tags.variableName) && /^(console|alert|prompt|confirm)$/.test(text))role="red";
        if(role)result.push(marks[role].range(node.from,node.to));
      }});
    }
    return Decoration.set(result,true);
  }
  return ViewPlugin.fromClass(class {
    constructor(view){this.decorations=ranges(view);}
    update(u){if(u.docChanged || u.viewportChanged || syntaxTree(u.startState)!==syntaxTree(u.state))this.decorations=ranges(u.view);}
  },{decorations:plugin=>plugin.decorations});
}
