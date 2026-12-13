// The base test of the L1 command_unit, written for kirimasim from the vectors
// of lsi-verification-handbook examples/local-code-coverage (run.py, vectors()
// for WIDTH=8 without the supplement): reset, then three permitted add
// transfers that are answered at once. It leaves DENY, XOR and a held
// response unhit.
module tb;
  logic clk, rst_n, req_valid, operation, enable, authorized, resp_ready;
  logic [7:0] a, b;
  wire req_ready, resp_valid, error;
  wire [7:0] result;
  command_unit dut(.clk(clk), .rst_n(rst_n), .req_valid(req_valid), .operation(operation),
                   .enable(enable), .authorized(authorized), .a(a), .b(b), .req_ready(req_ready),
                   .resp_valid(resp_valid), .resp_ready(resp_ready), .result(result), .error(error));
  task automatic cycle(input logic r, input logic valid, input logic op, input logic [7:0] x, y,
                       input logic en, auth, ready);
    rst_n = r; req_valid = valid; operation = op; a = x; b = y; enable = en; authorized = auth;
    resp_ready = ready;
    #5 clk = 1'b1;
    #5 clk = 1'b0;
  endtask
  task automatic idle(input logic r);
    cycle(r, 1'b0, 1'b1, 8'hff, 8'h00, 1'b0, 1'b1, 1'b1);
  endtask
  task automatic transfer(input logic [7:0] x, y);
    cycle(1'b1, 1'b1, 1'b0, x, y, 1'b1, 1'b1, 1'b1);         // IDLE takes the request
    cycle(1'b1, 1'b1, 1'b1, ~y, ~x, 1'b0, 1'b0, 1'b1);       // EXEC ignores busy inputs
    idle(1'b1);                                                // RESP is taken at once
    idle(1'b1);
    if (error || result !== x + y) $error("transfer %0d + %0d gave %0d", x, y, result);
  endtask
  initial begin
    clk = 1'b0;
    idle(1'b0);
    idle(1'b0);
    idle(1'b0);
    idle(1'b1);
    transfer(8'd1, 8'd2);
    transfer(8'd3, 8'd4);
    transfer(8'd0, 8'd0);
    $finish;
  end
endmodule
