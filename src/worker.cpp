#define main original_cli
#include "main.cpp"
#undef main
#include <io.h>
#include <fcntl.h>
#include <iostream>
#include <array>
thread_local std::vector<std::array<int,3>> events;
void emitted(int id,int t,int d){events.push_back({id,t,d});}
int main(int argc,char** argv){
 try {
  _setmode(_fileno(stdin),_O_BINARY);
  ggml_log_set(quiet_log,nullptr);
  Model m;
  load_model(m,"models/haas-ja-v1.5-f16.gguf",argv[1],16);
  auto mode=mode_vector(m,"verbatim");
  auto step=m.hp.hop_length*(1u<<m.hp.sub_stages);
  std::string dev=ggml_backend_name(m.backend);
  if(std::string(argv[1])=="vulkan"){
   if(dev.find("Vulkan")==std::string::npos) throw std::runtime_error("Vulkan unavailable");
   dev+=" ("+std::string(ggml_backend_dev_description(ggml_backend_get_device(m.backend)))+")";
  }
  if(m.hp.sample_rate!=16000 || (std::string(argv[1])=="cuda" && dev.find("CUDA")==std::string::npos)) throw std::runtime_error("backend/sample rate mismatch");
  std::cout<<"READY "<<dev<<" "<<step<<std::endl;
  uint64_t left;
  while(std::cin.read((char*)&left,8)){
   uint64_t start=0;
   std::vector<float> audio;
   while(left){
    size_t n=(size_t)std::min<uint64_t>(left,513600);
    std::vector<short> in(n-audio.size());
    if(in.size()&&!std::cin.read((char*)in.data(),in.size()*2))return 2;
    for(short x:in)audio.push_back(x/32768.f);
    size_t end=split_at_quiet_points(audio,480000,32000,1600).front().second;
    std::vector<float> slice(audio.begin(),audio.begin()+end);
    events.clear();
    if(end>=2*m.hp.hop_length){
     auto r=transcribe_offline_chunk(m,slice,mode,{},nullptr,nullptr,"");
     std::cout<<"B\t"<<start<<"\t"<<start+end<<"\t"<<r.text<<"\n";
     std::vector<int> ids;
     size_t prev=0;
     for(auto e:events){
      ids.push_back(e[0]);
      auto p=detokenize(m,ids);
      size_t z=0;
      while(z<p.size()&&z<r.text.size()&&p[z]==r.text[z])++z;
      while(z<r.text.size()&&((unsigned char)r.text[z]&192)==128)--z;
      z=std::max(z,prev);
      std::cout<<"E\t"<<start+uint64_t(e[1])*step<<"\t"<<e[0]<<"\t"<<e[2]<<"\t"<<r.text.substr(prev,z-prev)<<"\n";
      prev=z;
     }
     if(prev!=r.text.size())throw std::runtime_error("token mismatch");
     std::cout.flush();
    }
    start+=end;left-=end;
    audio.erase(audio.begin(),audio.begin()+end);
   }
   std::cout<<"DONE"<<std::endl;
  }
 }catch(std::exception& e){std::cerr<<e.what()<<std::endl;return 1;}
}
