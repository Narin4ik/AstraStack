// SPDX-License-Identifier: GPL-3.0-or-later
#include <linux/bpf.h>
#include <linux/if_ether.h>
#include <linux/ip.h>
#include <linux/udp.h>
#include "policy.h"

enum metric { SEEN, ALLOWED, BLOCKED, EXCESS, REQUEST, WOULD_DROP, DROPPED, COUNT };
struct window { __u64 epoch; __u32 count, requests; };

#ifdef FIXTURE
#include <arpa/inet.h>
#include <assert.h>
#define bpf_ntohs ntohs
#define bpf_ntohl ntohl
static __u64 totals[COUNT], second;
static struct window w;
static void increment(int key) { totals[key]++; }
static struct window *lookup(__u32 addr) { (void)addr; return &w; }
static __u64 now(void) { return second; }
#else
#include <bpf/bpf_helpers.h>
#include <bpf/bpf_endian.h>
struct {
    __uint(type, BPF_MAP_TYPE_LRU_HASH);
    __uint(max_entries, 65536);
    __type(key, __u32);
    __type(value, struct window);
} sources SEC(".maps");
struct {
    __uint(type, BPF_MAP_TYPE_ARRAY);
    __uint(max_entries, COUNT);
    __type(key, __u32);
    __type(value, __u64);
} metrics SEC(".maps");
static __always_inline void increment(__u32 key) {
    __u64 *value = bpf_map_lookup_elem(&metrics, &key);
    if (value) __sync_fetch_and_add(value, 1);
}
static __always_inline struct window *lookup(__u32 addr) {
    struct window *value = bpf_map_lookup_elem(&sources, &addr);
    if (!value) {
        struct window blank = {};
        bpf_map_update_elem(&sources, &addr, &blank, BPF_NOEXIST);
        value = bpf_map_lookup_elem(&sources, &addr);
    }
    return value;
}
static __always_inline __u64 now(void) { return bpf_ktime_get_ns()/1000000000ULL; }
#endif

static __always_inline int inspect(void *data,void *end) {
    struct ethhdr *eth = data;
    if ((void *)(eth+1)>end || bpf_ntohs(eth->h_proto)!=ETH_P_IP) return XDP_PASS;
    struct iphdr *ip = (void *)(eth+1);
    if ((void *)(ip+1)>end || ip->version!=4 || ip->ihl!=5 ||
        ip->protocol!=17 || (bpf_ntohs(ip->frag_off)&0x3fff)) return XDP_PASS;
    struct udphdr *udp = (void *)(ip+1);
    if ((void *)(udp+1)>end) return XDP_PASS;
    __u32 port=bpf_ntohs(udp->dest), addr=bpf_ntohl(ip->saddr);
    if (!GAME(port)) return XDP_PASS;
    increment(SEEN);
    if (ALLOW(addr)) { increment(ALLOWED); return XDP_PASS; }
    if (DENY(addr)) { increment(BLOCKED); goto reject; }
    unsigned char *payload=(void *)(udp+1);
    int handshake = (void *)(payload+1)<=end && bpf_ntohs(udp->len)>8 &&
                    ((*payload & 31)==PROPERTY);
    if (handshake) increment(REQUEST);
    struct window *bucket=lookup(addr);
    if (!bucket) return XDP_PASS;
    __u64 epoch=now();
    if (bucket->epoch!=epoch) {
        bucket->epoch=epoch;
        bucket->count=0;
        bucket->requests=0;
    }
    __sync_fetch_and_add(&bucket->count,1);
    if (handshake) __sync_fetch_and_add(&bucket->requests,1);
    if (bucket->count<=PPS && (!handshake || bucket->requests<=HPS)) return XDP_PASS;
    increment(EXCESS);
reject:
    if (!FILTERING) { increment(WOULD_DROP); return XDP_PASS; }
    increment(DROPPED);
    return XDP_DROP;
}
#ifndef FIXTURE
SEC("xdp") int astra_ingress(struct xdp_md *ctx) {
    return inspect((void *)(long)ctx->data,(void *)(long)ctx->data_end);
}
char astra_license[] SEC("license")="GPL";
#else
int main(void) {
    unsigned char packet[64]={};
    struct ethhdr *e=(void *)packet;
    struct iphdr *i=(void *)(e+1);
    struct udphdr *u=(void *)(i+1);
    unsigned char *payload=(void *)(u+1);
    void *end=payload+1;
    int decision=FILTERING ? XDP_DROP : XDP_PASS;
    e->h_proto=htons(ETH_P_IP);
    i->version=4; i->ihl=5; i->protocol=6; i->saddr=htonl(2);
    u->dest=htons(7777); u->len=htons(9);
    assert(inspect(packet,end)==XDP_PASS);
    i->protocol=17;
    assert(inspect(packet,packet+30)==XDP_PASS);
    assert(inspect(packet,end)==decision);
    u->dest=htons(22);
    assert(inspect(packet,end)==XDP_PASS);
    u->dest=htons(7777);
    i->saddr=htonl(1);
    for(int n=0;n<8;n++) assert(inspect(packet,end)==XDP_PASS);
    i->saddr=htonl(3);
    *payload=PROPERTY|0x20;
    assert(inspect(packet,end)==XDP_PASS);
    assert(inspect(packet,end)==decision);
    *payload=0;
    assert(inspect(packet,end)==XDP_PASS);
    assert(inspect(packet,end)==decision);
    second++;
    assert(inspect(packet,end)==XDP_PASS);
    assert(totals[REQUEST]==2 && totals[EXCESS]==2 && totals[BLOCKED]==1);
    assert(totals[FILTERING ? DROPPED : WOULD_DROP]==3);
}
#endif
