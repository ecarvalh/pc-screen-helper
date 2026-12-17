/* Confere as estruturas do ctypes com o cabecalho oficial do SDK. */
#include <windows.h>
#include <winternl.h>
#include <d3dkmthk.h>
#include <stddef.h>
#include <stdio.h>
int main(void){
 printf("perf=%d seg=%d\n",KMTQAITYPE_ADAPTERPERFDATA,KMTQAITYPE_GETSEGMENTSIZE);
 printf("size=%zu temp=%zu fan=%zu info=%zu\n",sizeof(D3DKMT_ADAPTER_PERFDATA),offsetof(D3DKMT_ADAPTER_PERFDATA,Temperature),offsetof(D3DKMT_ADAPTER_PERFDATA,FanRPM),sizeof(D3DKMT_ADAPTERINFO));
 return !(KMTQAITYPE_ADAPTERPERFDATA==62&&KMTQAITYPE_GETSEGMENTSIZE==3&&offsetof(D3DKMT_ADAPTER_PERFDATA,Temperature)==56&&offsetof(D3DKMT_ADAPTER_PERFDATA,FanRPM)==48&&sizeof(D3DKMT_ADAPTERINFO)==20);}
