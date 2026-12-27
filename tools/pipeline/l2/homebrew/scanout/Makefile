# Build: make OO_PS4_TOOLCHAIN=<toolchain dir> OUT=<out dir>   (needs clang + ld.lld)
TITLE      := VCFG Scanout Check
VERSION    := 1.00
TITLE_ID   := CUSA00002
CONTENT_ID := IV0000-CUSA00002_00-VCFGSCANOUT00000

TC   ?= $(OO_PS4_TOOLCHAIN)
OUT  ?= out
CDIR := linux
CC   := clang
LD   := ld.lld
GAME := $(OUT)/game

CFLAGS  := --target=x86_64-pc-freebsd12-elf -fPIC -funwind-tables -c -isysroot $(TC) -isystem $(TC)/include
LDFLAGS := -m elf_x86_64 -pie --script $(TC)/link.x --eh-frame-hdr -L$(TC)/lib -lc -lkernel -lSceVideoOut $(TC)/lib/crt1.o

all: $(GAME)/eboot.bin $(GAME)/sce_sys/param.sfo

$(OUT)/main.o: main.c
	mkdir -p $(OUT)
	$(CC) $(CFLAGS) -o $@ $<

$(OUT)/scanout.elf: $(OUT)/main.o
	$(LD) $< -o $@ $(LDFLAGS)

$(GAME)/eboot.bin: $(OUT)/scanout.elf
	mkdir -p $(GAME)
	$(TC)/bin/$(CDIR)/create-fself -in=$< -out=$(OUT)/scanout.oelf --eboot $@ --paid 0x3800000000000011

$(GAME)/sce_sys/param.sfo: Makefile
	mkdir -p $(GAME)/sce_sys
	rm -f $@
	$(TC)/bin/$(CDIR)/PkgTool.Core sfo_new $@
	$(TC)/bin/$(CDIR)/PkgTool.Core sfo_setentry $@ APP_TYPE --type Integer --maxsize 4 --value 1
	$(TC)/bin/$(CDIR)/PkgTool.Core sfo_setentry $@ APP_VER --type Utf8 --maxsize 8 --value '$(VERSION)'
	$(TC)/bin/$(CDIR)/PkgTool.Core sfo_setentry $@ ATTRIBUTE --type Integer --maxsize 4 --value 0
	$(TC)/bin/$(CDIR)/PkgTool.Core sfo_setentry $@ CATEGORY --type Utf8 --maxsize 4 --value 'gd'
	$(TC)/bin/$(CDIR)/PkgTool.Core sfo_setentry $@ CONTENT_ID --type Utf8 --maxsize 48 --value '$(CONTENT_ID)'
	$(TC)/bin/$(CDIR)/PkgTool.Core sfo_setentry $@ DOWNLOAD_DATA_SIZE --type Integer --maxsize 4 --value 0
	$(TC)/bin/$(CDIR)/PkgTool.Core sfo_setentry $@ SYSTEM_VER --type Integer --maxsize 4 --value 0
	$(TC)/bin/$(CDIR)/PkgTool.Core sfo_setentry $@ TITLE --type Utf8 --maxsize 128 --value '$(TITLE)'
	$(TC)/bin/$(CDIR)/PkgTool.Core sfo_setentry $@ TITLE_ID --type Utf8 --maxsize 12 --value '$(TITLE_ID)'
	$(TC)/bin/$(CDIR)/PkgTool.Core sfo_setentry $@ VERSION --type Utf8 --maxsize 8 --value '$(VERSION)'

clean:
	rm -rf $(OUT)
