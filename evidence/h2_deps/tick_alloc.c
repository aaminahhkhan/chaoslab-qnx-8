#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <time.h>
#include <pthread.h>
#include <sched.h>
#include <sys/mman.h>
#include <sys/resource.h>
static uint64_t ns(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (uint64_t)t.tv_sec*1000000000ull+t.tv_nsec;}
int main(void){ struct sched_param p={.sched_priority=52}; pthread_setschedparam(pthread_self(),SCHED_FIFO,&p);
  struct rlimit r; getrlimit(RLIMIT_AS,&r); r.rlim_cur=32u<<20; setrlimit(RLIMIT_AS,&r);
  uint64_t worst=0,sum=0; unsigned over5=0; const unsigned n=1500;
  for(unsigned i=0;i<n;i++){ uint64_t t0=ns(); void*q=mmap(NULL,256u*1024u,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANON,-1,0); if(q==MAP_FAILED) return 2; memset(q,0x5A,256u*1024u); munmap(q,256u*1024u); uint64_t d=ns()-t0; sum+=d; if(d>worst)worst=d; if(d>5000000)over5++;
    struct timespec s={0,10000000}; nanosleep(&s,NULL);}
  printf("256K map+touch+unmap x%u: mean_ms=%.3f worst_ms=%.2f over_5ms=%u\n",n,sum/1e6/n,worst/1e6,over5); return 0;}
