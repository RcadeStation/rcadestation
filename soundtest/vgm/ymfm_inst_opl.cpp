// ymfm's OPL code plus explicit instantiations of the register templates Sound Test uses directly.
#include "ymfm_opl.cpp"
namespace ymfm { template class opl_registers_base<1>; template class opl_registers_base<2>; template class opl_registers_base<3>; }
