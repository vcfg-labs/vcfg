ENTRY(_start)
SECTIONS {
  . = 0;
  .text : {
    *(.text.start)
    *(.text .text.*)
  }
  .rodata : { *(.rodata .rodata.*) }
  .data : { *(.data .data.* .data.rel.ro .data.rel.ro.*) }
  .vpad_end : { KEEP(*(.vpad_end)) }
  .bss : { *(.bss .bss.*) *(COMMON) }
  /DISCARD/ : {
    *(.note .note.*) *(.comment) *(.eh_frame .eh_frame_hdr) *(.interp)
    *(.dynsym) *(.dynstr) *(.hash) *(.gnu.hash) *(.dynamic) *(.gnu.version*)
  }
}
