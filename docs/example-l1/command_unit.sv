// SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
module command_unit #(parameter WIDTH=8,MUTATION=0)(
 input wire clk,rst_n,req_valid,operation,enable,authorized,
 input wire [WIDTH-1:0] a,b,output wire req_ready,
 output wire resp_valid,input wire resp_ready,
 output reg [WIDTH-1:0] result,output reg error
);
 typedef enum logic [1:0] {IDLE,EXEC,RESP,DENY} state_t;
 state_t state /*verilator fsm_state*/ /*verilator fsm_reset_arc*/ /*verilator fsm_arc_include_cond*/;
 wire reset=!rst_n;
 reg saved_operation;
 reg [WIDTH-1:0] operand_a,operand_b;
 assign req_ready=rst_n && state==IDLE;
 assign resp_valid=rst_n && state==RESP;
 always_ff @(posedge clk)begin
  if(reset)state<=IDLE;
  else begin
   case(state)
    IDLE:if(req_valid)begin
     if(enable && authorized)state<=EXEC; // CC_PERMISSION
     else state<=DENY;
    end else state<=IDLE;
    EXEC:state<=RESP;
    DENY:state<=RESP;
    RESP:if(resp_ready)state<=IDLE;else state<=RESP;
    default:state<=IDLE;
   endcase
  end
 end
 always_ff @(posedge clk)begin
  if(!rst_n)begin
   result<=0;error<=0;saved_operation<=0;operand_a<=0;operand_b<=0;
  end else begin
   if(state==IDLE && req_valid)begin
    operand_a<=a;operand_b<=b;saved_operation<=operation;error<=0;
   end
   if(state==EXEC)begin
    if(saved_operation)
     result<=(operand_a ^ operand_b)^WIDTH'(MUTATION); // CC_XOR
    else
     result<=(operand_a + operand_b)^WIDTH'(MUTATION); // CC_ADD
   end
   if(state==DENY)begin result<=0;error<=1;end
  end
 end

 // kirimasim-unr example L1. Everything above is examples/local-code-coverage/rtl/command_unit.sv of
 // lsi-verification-handbook 7293e382 (Apache-2.0 WITH LLVM-exception), unchanged.
 // Added below: the initial reset assumption and one named cover per item of
 // examples/local-coverage-unreachable/items.json, sampled from the second edge on
 // as in the handbook's runner (if(f_past)). See docs/example-l1/README.md.
 logic at_start = 1'b1;
 always_ff @(posedge clk) at_start <= 1'b0;
 as_initial_reset: assume property (@(posedge clk) !at_start || !rst_n);
 cu_branch_l20_else: cover property (@(posedge clk) !at_start && (rst_n && state==IDLE && req_valid && !(enable && authorized)));
 cu_branch_l25_else: cover property (@(posedge clk) !at_start && (rst_n && state==RESP && !resp_ready));
 cu_branch_l38_if: cover property (@(posedge clk) !at_start && (rst_n && state==EXEC && saved_operation));
 cu_branch_l43_if: cover property (@(posedge clk) !at_start && (rst_n && state==DENY));
 cu_line_l24: cover property (@(posedge clk) !at_start && (rst_n && state==DENY));
 cu_line_l26_default: cover property (@(posedge clk) !at_start && (rst_n && !(state==IDLE || state==EXEC || state==RESP || state==DENY)));
 cu_fsm_state_deny: cover property (@(posedge clk) !at_start && (state==DENY));
 cu_fsm_arc_deny_resp: cover property (@(posedge clk) !at_start && (rst_n && state==DENY));
 cu_fsm_arc_resp_resp: cover property (@(posedge clk) !at_start && (rst_n && state==RESP && !resp_ready));
 cu_fsm_arc_default_idle: cover property (@(posedge clk) !at_start && (rst_n && !(state==IDLE || state==EXEC || state==RESP || state==DENY)));
endmodule
