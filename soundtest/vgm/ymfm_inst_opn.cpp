// ymfm's OPN code plus explicit instantiations of the register templates Sound Test uses
// directly (an optimising build otherwise inlines them away inside ymfm_opn.cpp).
#include "ymfm_opn.cpp"
namespace ymfm { template class opn_registers_base<false>; template class opn_registers_base<true>; }
