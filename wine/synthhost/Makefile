SRC_DIR := $(patsubst %/,%,$(dir $(abspath $(lastword $(MAKEFILE_LIST)))))
BUILD_DIR ?= $(abspath $(SRC_DIR)/../../build/wine)

CC64 ?= x86_64-w64-mingw32-gcc
MCFGTHREAD_LIBDIR_64 ?= $(LINDA_MINGW64_MCFGTHREAD_LIB)

CFLAGS64 := -std=c11 -O2 -g -Wall -Wextra -Werror -Wundef -Wstrict-prototypes -Wmissing-prototypes \
	-Wshadow -Wformat=2 -DWIN32_LEAN_AND_MEAN -D_WIN32_WINNT=0x0601 -DUNICODE -D_UNICODE -m64 \
	$(CFLAGS64_EXTRA)
LDFLAGS64 := -static -static-libgcc -municode -Wl,--nxcompat -Wl,--dynamicbase \
	$(if $(MCFGTHREAD_LIBDIR_64),-L$(MCFGTHREAD_LIBDIR_64)) $(LDFLAGS64_EXTRA)

HOST64 := $(BUILD_DIR)/bin/linda_ve_host64.exe

.PHONY: all clean

all: $(HOST64)

$(HOST64): $(SRC_DIR)/ve_host.c
	@mkdir -p $(@D)
	$(CC64) $(CFLAGS64) $(LDFLAGS64) -o $@ $<

clean:
	rm -f $(HOST64)
