"use client";

import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import { FileText, ImagePlus, MoreHorizontal, Presentation } from "lucide-react";
import { useRef, type ChangeEvent } from "react";

import { Button } from "@/components/ui/button";

interface ChatInputProps {
  disabled: boolean;
  documentStatus: string | null;
  onImageSelected: (file: File) => void;
  onDocumentSelected: (file: File) => void;
  onCreateArtifact: () => void;
}

function selectedFile(event: ChangeEvent<HTMLInputElement>): File | null {
  const file = event.currentTarget.files?.[0] ?? null;
  event.currentTarget.value = "";
  return file;
}

export function ChatInput({
  disabled,
  documentStatus,
  onImageSelected,
  onDocumentSelected,
  onCreateArtifact,
}: ChatInputProps): React.JSX.Element {
  const imageInputRef = useRef<HTMLInputElement>(null);
  const documentInputRef = useRef<HTMLInputElement>(null);

  return (
    <div className="flex items-center gap-2">
      <input
        ref={imageInputRef}
        type="file"
        accept="image/jpeg,image/png,image/webp"
        className="sr-only"
        aria-label="Upload an image"
        onChange={(event) => {
          const file = selectedFile(event);
          if (file) onImageSelected(file);
        }}
      />
      <input
        ref={documentInputRef}
        type="file"
        accept=".pdf,.docx,.pptx,.xlsx,.csv"
        className="sr-only"
        aria-label="Upload a document"
        onChange={(event) => {
          const file = selectedFile(event);
          if (file) onDocumentSelected(file);
        }}
      />
      <DropdownMenu.Root>
        <DropdownMenu.Trigger asChild>
          <Button
            type="button"
            size="icon"
            variant="outline"
            disabled={disabled}
            aria-label="More chat actions"
            className="border-white/[0.09] bg-white/[0.025] text-muted-foreground"
          >
            <MoreHorizontal size={17} />
          </Button>
        </DropdownMenu.Trigger>
        <DropdownMenu.Portal>
          <DropdownMenu.Content
            align="start"
            sideOffset={6}
            className="z-50 min-w-56 rounded-lg border border-border bg-slate-950 p-1 shadow-xl"
          >
            <DropdownMenu.Item
              onSelect={() => imageInputRef.current?.click()}
              className="flex cursor-pointer items-center gap-2 rounded-md px-3 py-2 text-sm outline-none hover:bg-white/10 focus:bg-white/10"
            >
              <ImagePlus size={15} /> Upload Image
            </DropdownMenu.Item>
            <DropdownMenu.Item
              onSelect={() => documentInputRef.current?.click()}
              className="flex cursor-pointer items-center gap-2 rounded-md px-3 py-2 text-sm outline-none hover:bg-white/10 focus:bg-white/10"
            >
              <FileText size={15} /> Upload Document (PDF, DOCX, PPTX, XLSX, CSV)
            </DropdownMenu.Item>
            <DropdownMenu.Separator className="my-1 h-px bg-white/10" />
            <DropdownMenu.Item
              onSelect={onCreateArtifact}
              className="flex cursor-pointer items-center gap-2 rounded-md px-3 py-2 text-sm outline-none hover:bg-white/10 focus:bg-white/10"
            >
              <Presentation size={15} /> Create Graph/PPT
            </DropdownMenu.Item>
          </DropdownMenu.Content>
        </DropdownMenu.Portal>
      </DropdownMenu.Root>
      {documentStatus && (
        <p role="status" className="text-xs text-muted-foreground">{documentStatus}</p>
      )}
    </div>
  );
}
