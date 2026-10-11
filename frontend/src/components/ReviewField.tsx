import { type ComponentProps } from "react";
import { Field, FieldGroup, FieldLabel } from "@/components/ui/field";

// Keep implicit native labels intact while sharing the shadcn field layout.
export function ReviewField(props: ComponentProps<"label">) {
  return (
    <FieldGroup>
      <Field>
        <FieldLabel {...props} />
      </Field>
    </FieldGroup>
  );
}
