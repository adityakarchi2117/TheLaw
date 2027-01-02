import { toast } from "sonner";
export function download(blob: Blob, name: string) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 30000);
}
export function copy(s: string) {
  if (!navigator.clipboard) return toast.error("Clipboard unavailable");
  navigator.clipboard
    .writeText(s)
    .then(() => toast.success("Copied"))
    .catch(() => toast.error("Clipboard unavailable"));
}
export function validate(file: File, limit: number) {
  if (!/\.(pdf|docx|txt)$/i.test(file.name))
    return "Choose a PDF, DOCX or TXT file.";
  if (!file.size || file.size > limit)
    return "File is empty or exceeds the upload limit.";
}
