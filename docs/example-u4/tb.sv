module tb;
  logic clk, en;
  ring dut(.clk(clk), .en(en));
  initial begin
    clk = 0;
    if ($test$plusargs("drive")) en = 1;
    else if ($test$plusargs("unknown")) en = 1'bx;
    else en = 0;
    repeat (4) begin
      #5 clk = 1;
      #5 clk = 0;
    end
    $finish;
  end
endmodule
