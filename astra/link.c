// SPDX-License-Identifier: GPL-3.0-or-later
#include <net/if.h>
#include <linux/if_link.h>
#include <bpf/bpf.h>
#include <bpf/libbpf.h>
#include <string.h>
int main(int argc,char **argv) {
    if (argc!=4) return 1;
    int fd=bpf_obj_get(argv[3]), index=if_nametoindex(argv[2]);
    if (fd<0 || !index) return 2;
    if (!strcmp(argv[1],"attach"))
        return bpf_xdp_attach(index,fd,XDP_FLAGS_SKB_MODE|XDP_FLAGS_UPDATE_IF_NOEXIST,NULL)!=0;
    if (strcmp(argv[1],"detach")) return 3;
    LIBBPF_OPTS(bpf_xdp_attach_opts, opts, .old_prog_fd=fd);
    return bpf_xdp_detach(index,XDP_FLAGS_SKB_MODE|XDP_FLAGS_REPLACE,&opts)!=0;
}
