import type { ButtonHTMLAttributes } from "react";
import { Slot } from "@radix-ui/react-slot";
import { cva } from "class-variance-authority";

const styles = cva(
  "rounded-lg px-4 py-2 font-semibold focus-visible:outline-teal-300 disabled:opacity-50",
  {
    variants: {
      variant: {
        primary: "bg-teal-300 text-slate-950 hover:bg-teal-200",
        secondary: "border border-slate-600 hover:bg-slate-800",
      },
    },
    defaultVariants: { variant: "primary" },
  },
);
export function Button({
  asChild,
  variant,
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  asChild?: boolean;
  variant?: "primary" | "secondary";
}) {
  const Element = asChild ? Slot : "button";
  return <Element className={styles({ variant })} {...props} />;
}
