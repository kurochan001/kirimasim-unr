// A base test of the L1 guarded_unit, written for kirimasim-unr: reset, then
// two permitted add transfers in the functional mode (test_mode low) that are
// answered at once. It leaves GU_DENY, GU_STALL, GU_GUARD and GU_TEST unhit.
// The handbook does not measure this circuit; this test is not from it.
module tb;
  logic clk, rst_n, test_mode, req_valid, enable, authorized, resp_ready;
  logic [3:0] a, b;
  wire req_ready, resp_valid, error, stalled, fault;
  wire [3:0] result;
  guarded_unit dut(.clk(clk), .rst_n(rst_n), .test_mode(test_mode), .req_valid(req_valid),
                   .enable(enable), .authorized(authorized), .a(a), .b(b), .req_ready(req_ready),
                   .resp_valid(resp_valid), .resp_ready(resp_ready), .result(result), .error(error),
                   .stalled(stalled), .fault(fault));
  task automatic cycle(input logic r, input logic valid, input logic [3:0] x, y);
    rst_n = r; test_mode = 1'b0; req_valid = valid; a = x; b = y; enable = 1'b1; authorized = 1'b1;
    resp_ready = 1'b1;
    #5 clk = 1'b1;
    #5 clk = 1'b0;
  endtask
  task automatic transfer(input logic [3:0] x, y);
    cycle(1'b1, 1'b1, x, y);   // IDLE takes the request
    cycle(1'b1, 1'b0, 0, 0);   // EXEC
    cycle(1'b1, 1'b0, 0, 0);   // RESP is taken at once
    if (error || result !== 4'(x + y)) $error("transfer %0d + %0d gave %0d", x, y, result);
  endtask
  initial begin
    clk = 1'b0;
    cycle(1'b0, 1'b0, 0, 0);
    cycle(1'b0, 1'b0, 0, 0);
    transfer(4'd3, 4'd4);
    transfer(4'd9, 4'd9);
    $finish;
  end
endmodule
