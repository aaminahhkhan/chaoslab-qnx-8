#include <stdio.h>
#include <stdint.h>
#include <time.h>
#include <sys/mman.h>
#include <sys/resource.h>
static uint64_t ns(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (uint64_t)t.tv_sec*1000000000ull+t.tv_nsec;}
int main(void){ struct rlimit r; getrlimit(RLIMIT_AS,&r); r.rlim_cur=32u<<20; setrlimit(RLIMIT_AS,&r);
  uint64_t t0=ns(); unsigned calls=0;
  for(size_t piece=1u<<20; piece>=4096u; piece>>=2) for(unsigned i=0;i<65536u;++i){ calls++; if(mmap(NULL,piece,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANON|MAP_LAZY,-1,0)==MAP_FAILED) break; }
  uint64_t t1=ns(); void*p=mmap(NULL,256u*1024u,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANON,-1,0); uint64_t t2=ns();
  printf("leak_ms=%.2f mmap_calls=%u then_256K=%s check_ms=%.3f\n",(t1-t0)/1e6,calls,p==MAP_FAILED?"failed":"ok",(t2-t1)/1e6); return 0;}
