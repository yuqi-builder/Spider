import React, { useEffect, useRef } from "react";
import { EditorState, Compartment } from "@codemirror/state";
import { EditorView, keymap, lineNumbers, highlightActiveLine, drawSelection } from "@codemirror/view";
import { defaultKeymap, history, historyKeymap } from "@codemirror/commands";
import { searchKeymap, highlightSelectionMatches } from "@codemirror/search";
import { syntaxHighlighting, defaultHighlightStyle, foldGutter, foldKeymap, bracketMatching } from "@codemirror/language";
import { json } from "@codemirror/lang-json";
import { python } from "@codemirror/lang-python";
import { javascript } from "@codemirror/lang-javascript";
import { html } from "@codemirror/lang-html";
import { xml } from "@codemirror/lang-xml";
import { oneDark } from "@codemirror/theme-one-dark";

export type EditorLang = "json" | "python" | "javascript" | "html" | "xml" | "text";

interface CodeEditorProps {
  value: string;
  onChange?: (val: string) => void;
  language?: EditorLang;
  readOnly?: boolean;
  dark?: boolean;
  height?: string;
  minHeight?: string;
  lineWrap?: boolean;
  className?: string;
}

function langExt(lang: EditorLang) {
  switch (lang) {
    case "json":
      return json();
    case "python":
      return python();
    case "javascript":
      return javascript();
    case "html":
      return html();
    case "xml":
      return xml();
    default:
      return [];
  }
}

export const CodeEditor: React.FC<CodeEditorProps> = ({
  value,
  onChange,
  language = "text",
  readOnly = false,
  dark = false,
  height,
  minHeight = "120px",
  lineWrap = true,
  className = "",
}) => {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const viewRef = useRef<EditorView | null>(null);
  const onChangeRef = useRef(onChange);
  onChangeRef.current = onChange;

  const langComp = useRef(new Compartment());
  const themeComp = useRef(new Compartment());
  const roComp = useRef(new Compartment());
  const wrapComp = useRef(new Compartment());

  useEffect(() => {
    if (!hostRef.current) return;
    const state = EditorState.create({
      doc: value,
      extensions: [
        lineNumbers(),
        foldGutter(),
        drawSelection(),
        bracketMatching(),
        highlightSelectionMatches(),
        history(),
        keymap.of([...defaultKeymap, ...historyKeymap, ...foldKeymap, ...searchKeymap]),
        !readOnly ? highlightActiveLine() : [],
        langComp.current.of(langExt(language)),
        themeComp.current.of(dark ? oneDark : syntaxHighlighting(defaultHighlightStyle, { fallback: true })),
        roComp.current.of(EditorState.readOnly.of(readOnly)),
        wrapComp.current.of(lineWrap ? EditorView.lineWrapping : []),
        EditorView.updateListener.of((u) => {
          if (u.docChanged && onChangeRef.current) {
            onChangeRef.current(u.state.doc.toString());
          }
        }),
      ],
    });
    const view = new EditorView({ state, parent: hostRef.current });
    viewRef.current = view;
    return () => {
      view.destroy();
      viewRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    const view = viewRef.current;
    if (!view) return;
    const cur = view.state.doc.toString();
    if (cur !== value) {
      view.dispatch({ changes: { from: 0, to: cur.length, insert: value } });
    }
  }, [value]);

  useEffect(() => {
    viewRef.current?.dispatch({
      effects: [
        langComp.current.reconfigure(langExt(language)),
        themeComp.current.reconfigure(dark ? oneDark : syntaxHighlighting(defaultHighlightStyle, { fallback: true })),
        roComp.current.reconfigure(EditorState.readOnly.of(readOnly)),
        wrapComp.current.reconfigure(lineWrap ? EditorView.lineWrapping : []),
      ],
    });
  }, [language, dark, readOnly, lineWrap]);

  return (
    <div
      ref={hostRef}
      style={{ height, minHeight }}
      className={`overflow-hidden border border-[var(--border-subtle)] rounded-md bg-[var(--bg-canvas)] ${className}`}
    />
  );
};
