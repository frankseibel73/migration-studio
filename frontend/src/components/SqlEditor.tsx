import "./SqlEditor.css";
import Editor, { loader } from "@monaco-editor/react";
import * as monaco from "monaco-editor";
import EditorWorker from "monaco-editor/editor/editor.worker?worker";

// Bundle Monaco locally (no CDN) so the app works fully offline. SQL needs only basic tokenization,
// so the base editor worker is all that is required.
(self as unknown as { MonacoEnvironment: monaco.Environment }).MonacoEnvironment = {
  getWorker: () => new EditorWorker(),
};
loader.config({ monaco });

export interface SqlEditorProps {
  value: string;
  onChange: (value: string) => void;
  height?: number | string;
  readOnly?: boolean;
}

/** Monaco-backed T-SQL editor. Loaded lazily by the steps that use it. */
export default function SqlEditor({ value, onChange, height = 220, readOnly = false }: SqlEditorProps) {
  return (
    <div className="sql-editor">
      <Editor
        height={height}
        language="sql"
        value={value}
        onChange={(v) => onChange(v ?? "")}
        options={{
          readOnly,
          minimap: { enabled: false },
          fontSize: 13,
          fontFamily: "ui-monospace, 'SF Mono', Menlo, Consolas, monospace",
          lineNumbers: "on",
          scrollBeyondLastLine: false,
          automaticLayout: true,
          wordWrap: "on",
          renderLineHighlight: "none",
          padding: { top: 8, bottom: 8 },
          ariaLabel: "SQL editor",
          tabSize: 4,
        }}
        loading={<div className="sql-editor__loading">Loading editor…</div>}
      />
    </div>
  );
}
