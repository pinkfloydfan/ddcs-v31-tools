# SPDX-License-Identifier: GPL-3.0-or-later
CC = arm-linux-gnueabi-gcc
CFLAGS = -march=armv5te -mtune=arm926ej-s -marm -Os -ffreestanding -fno-builtin -fno-stack-protector -fno-pic -Wall -Wextra
posrd: posrd.c
	$(CC) $(CFLAGS) -static -nostdlib -Wl,--build-id=none -o $@ $< -lgcc
# Without make: run the line above by hand.
clean:
	rm -f posrd
