#include <stdio.h>
#include <stdint.h>
#include <fcntl.h>
#include <unistd.h>
#include "h2_common.h"   /* targets/h2_deps/h2_common.h at the time of the probe (timer created with the inherit flag) */
static uint64_t ns(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (uint64_t)t.tv_sec*1000000000ull+t.tv_nsec;}
int main(int c,char**v){ (void)c; h2_priority("diag",58); int mode=v[1][0]-'0';
  int fd=open("/dev/shmem/h2_diag",O_RDWR|O_CREAT,0644); if(fd<0)return 1; if(write(fd,"x",1)!=1)return 1;
  int chid=ChannelCreate(_NTO_CHF_PRIVATE); int coid=ConnectAttach(0,0,chid,_NTO_SIDE_CHANNEL,0); struct sigevent ev; SIGEV_PULSE_INIT(&ev,coid,(v[1][1]=='e')?58:SIGEV_PULSE_PRIO_INHERIT,1,0); timer_t tm; timer_create(CLOCK_MONOTONIC,&ev,&tm); struct itimerspec it={{0,5000000},{0,5000000}}; timer_settime(tm,0,&it,NULL); struct _pulse p; uint64_t last=ns(),worst=0,worst_at=0,start=last; char b[8];
  for(int i=0;i<400;i++){ if(MsgReceivePulse(chid,&p,sizeof p,NULL)<0)continue;
    uint64_t t0=ns();
    if(mode==1){ if(pread(fd,b,1,0)<0) return 2; }
    if(mode==2){ int f=open("/dev/shmem/h2_diag2",O_WRONLY|O_CREAT|O_TRUNC,0644); if(f>=0){ if(write(f,"y",1)!=1){} close(f);} }
    if(mode==3){ printf("."); fflush(stdout); }
    uint64_t t1=ns(); uint64_t gap=t1-last; if(gap>worst){worst=gap;worst_at=t0-start;} last=t1; }
  fprintf(stderr,"mode=%d worst_gap_ms=%.1f at_ms=%.0f\n",mode,worst/1e6,worst_at/1e6); unlink("/dev/shmem/h2_diag"); return 0; }
