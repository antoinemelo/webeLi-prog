// Use the HTML grammar in a worker: validation should never block a selection.
import {parser} from "@lezer/html";
const optionalEnd=new Set("html head body p li dt dd rt rp optgroup option colgroup thead tbody tfoot tr td th".split(" "));
const voidElements=new Set("area base br col embed hr img input link meta source track wbr".split(" "));
export function inspectHtml(text){
  const found=[], ids=new Set(), names=[], scopes=[];
  const read=node=>text.slice(node.from,node.to);
  const tagName=node=>{const tag=node.getChild("TagName");return tag?read(tag).toLowerCase():"";};
  const add=(key,node,severity="warning")=>{
    if(found.length<60)found.push({key,from:node.from,to:Math.min(node.to,node.from+150),severity});
  };
  const tree=parser.parse(text);
  let explainedUntil=-1;
  let doctype=false;
  tree.iterate({
    enter(ref){
      if(found.length>=60)return false;
      const node=ref.node;
      if(node.name==="DoctypeDecl")doctype=true;
      if(node.name==="MismatchedCloseTag"){
        add(voidElements.has(tagName(node))?"VoidClosingTag":"UnexpectedClosingTag",node);return false;
      }
      if(node.name!=="Element"){
        if(node.type.isError && node.from>explainedUntil)add("SyntaxError",node);
        return;
      }
      const tag=node.getChild("OpenTag") || node.getChild("SelfClosingTag");
      if(!tag){names.push("");return;}
      const name=tagName(tag),label=tag.getChild("TagName") || tag;
      names.push(name);
      if(name==="svg" || name==="math"){names.pop();return false;}
      if(name==="template")scopes.push(new Set());
      if(name==="html" && !doctype)add("MissingDoctype",label,"info");
      if(name==="form" && names.slice(0,-1).includes("form"))add("NestedForm",label);
      const attrs=new Map();let incomplete=false;
      for(const attr of tag.getChildren("Attribute")){
        const key=attr.getChild("AttributeName");
        if(!key)continue;
        const id=read(key).toLowerCase(),value=attr.getChild("AttributeValue") || attr.getChild("UnquotedAttributeValue");
        if(attrs.has(id))add("DuplicateAttribute",key);
        if(value?.getChild("⚠")){add("UnclosedAttribute",value);incomplete=true;explainedUntil=Math.max(explainedUntil,tag.to);}
        attrs.set(id,value);
      }
      const id=attrs.get("id");
      if(id){
        const value=read(id).replace(/^["']|["']$/g,""), scope=scopes.at(-1) || ids;
        if(value && scope.has(value))add("DuplicateId",id);
        scope.add(value);
      }
      if(name==="img"){
        if(!attrs.has("alt"))add("ImageAlt",label,"info");
        if(!attrs.has("src") && !attrs.has("srcset") && names.at(-2)!=="picture")add("ImageSource",label);
      }
      if(!incomplete && !voidElements.has(name) && !optionalEnd.has(name) && !node.getChild("CloseTag")){
        // In an unquoted attribute value the final slash can be part of the value.
        const last=tag.getChildren("Attribute").at(-1)?.getChild("UnquotedAttributeValue");
        const selfClosing=text.slice(tag.to-2,tag.to)==="/>" && !(last && read(last).endsWith("/"));
        if(selfClosing || tag.getChild("EndTag"))add(selfClosing?"SelfClosingTag":"MissingClosingTag",label);
      }
    },
    leave(ref){
      if(ref.name==="Element" && names.pop()==="template")scopes.pop();
    }
  });
  return found;
}
self.onmessage=event=>self.postMessage(inspectHtml(event.data));
